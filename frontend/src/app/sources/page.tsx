"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useRouter } from "next/navigation";
import SourcesTable from "@/components/SourcesTable";
import {
  fetchSources,
  fetchProjects,
  createSource,
  updateSource,
  deleteSource,
  syncSource,
  uploadFile,
  addSourceToProject,
  removeSourceFromProject,
  testConnection,
  type Source,
  type Project,
  type SourceConfig,
  type TestConnectionResult,
} from "@/lib/api";
import SourceGovernanceDialog from "@/components/SourceGovernanceDialog";
import { useI18n } from "@/lib/i18n";
import { useCurrentUser } from "@/lib/useCurrentUser";

export default function SourcesPage() {
  const { t } = useI18n();
  const router = useRouter();
  const { canWrite, isAdmin } = useCurrentUser();
  const [governanceTarget, setGovernanceTarget] = useState<Source | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [loading, setLoading] = useState(true);
  const [editTarget, setEditTarget] = useState<Source | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Source | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [toast, setToast] = useState<{ message: string; type: "info" | "success" | "error" } | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);

  const loadSources = useCallback(async () => {
    setLoading(true);
    const [data, projs] = await Promise.all([fetchSources(), fetchProjects()]);
    setSources(data);
    setProjects(projs);
    setLoading(false);
  }, []);

  useEffect(() => { loadSources(); }, [loadSources]);

  const handleRefresh = async () => {
    setRefreshing(true);
    const data = await fetchSources();
    setSources(data);
    setRefreshing(false);
  };

  const showToast = (message: string, type: "info" | "success" | "error" = "info") => {
    setToast({ message, type });
    setTimeout(() => setToast(null), 4000);
  };

  const handleEdit = async (name: string, schedule: string, config: SourceConfig, projectId?: string) => {
    if (!editTarget) return;
    setError(null);
    try {
      const updated = await updateSource(editTarget.id, { name, sync_schedule: schedule, config });
      const oldProjectId = editTarget.projectIds?.[0];
      if (oldProjectId && oldProjectId !== projectId) {
        try { await removeSourceFromProject(oldProjectId, editTarget.id); } catch { /* best-effort */ }
      }
      if (projectId && projectId !== oldProjectId) {
        try { await addSourceToProject(projectId, editTarget.id); } catch { /* best-effort */ }
      }
      updated.projectIds = projectId ? [projectId] : [];
      setSources((prev) => prev.map((s) => (s.id === editTarget.id ? updated : s)));
      setEditTarget(null);
      showToast(t("srcs.toast.updated", { name }), "success");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("srcs.err.update"));
    }
  };

  const handleSync = async (source: Source) => {
    showToast(t("srcs.toast.syncStart", { name: source.name }), "info");
    try {
      await syncSource(source.id);
      setSources((prev) =>
        prev.map((s) => (s.id === source.id ? { ...s, status: "warning" as const } : s))
      );
      setTimeout(loadSources, 5000);
      setTimeout(loadSources, 15000);
    } catch (err) {
      showToast(err instanceof Error ? err.message : t("srcs.toast.syncFailed"), "error");
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setError(null);
    try {
      await deleteSource(deleteTarget.id);
      setSources((prev) => prev.filter((s) => s.id !== deleteTarget.id));
      showToast(t("srcs.toast.deleted", { name: deleteTarget.name }), "success");
      setDeleteTarget(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("srcs.err.delete"));
    }
  };

  const handleBulkSync = async (ids: string[]) => {
    showToast(t("srct.syncStarted", { n: ids.length }), "info");
    try {
      await Promise.all(ids.map((id) => syncSource(id)));
      setSources((prev) =>
        prev.map((s) => ids.includes(s.id) ? { ...s, status: "warning" as const } : s)
      );
      setTimeout(loadSources, 5000);
    } catch (err) {
      showToast(err instanceof Error ? err.message : t("srcs.toast.syncFailed"), "error");
    }
  };

  const handleBulkDelete = async (ids: string[]) => {
    setError(null);
    try {
      await Promise.all(ids.map((id) => deleteSource(id)));
      setSources((prev) => prev.filter((s) => !ids.includes(s.id)));
      showToast(t("srcs.toast.deleted", { name: `${ids.length} sources` }), "success");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("srcs.err.delete"));
    }
  };

  const activeCount = sources.filter(s => s.status === "healthy").length;
  const errorCount = sources.filter(s => s.status === "error").length;
  const syncingCount = sources.filter(s => s.status === "warning").length;

  return (
    <div className="mx-auto max-w-6xl">
      {/* Header */}
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">{t("dash.panel.dataSources")}</h1>
          <p className="text-2sm text-muted-foreground">{t("srcs.subtitle")}</p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={handleRefresh}
            disabled={loading || refreshing}
            className="inline-flex items-center gap-2 rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary disabled:opacity-50"
          >
            <svg className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0 3.181 3.183a8.25 8.25 0 0 0 13.803-3.7M4.031 9.865a8.25 8.25 0 0 1 13.803-3.7l3.181 3.182" />
            </svg>
            {t("srcs.refresh")}
          </button>
          {canWrite && (
            <button
              type="button"
              onClick={() => router.push("/sources/add")}
              className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90"
            >
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
              </svg>
              {t("dash.addSource")}
            </button>
          )}
        </div>
      </div>

      {/* Stat strip — click a tile to filter the table by status */}
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatTile
          label={t("srcs.tile.total")}
          value={sources.length}
          active={statusFilter === ""}
          dot="bg-primary"
          onClick={() => setStatusFilter("")}
          loading={loading}
        />
        <StatTile
          label={t("dash.status.active")}
          value={activeCount}
          active={statusFilter === "healthy"}
          dot="bg-emerald-500"
          onClick={() => setStatusFilter((f) => (f === "healthy" ? "" : "healthy"))}
          loading={loading}
        />
        <StatTile
          label={t("dash.status.syncing")}
          value={syncingCount}
          active={statusFilter === "warning"}
          dot="bg-amber-500"
          onClick={() => setStatusFilter((f) => (f === "warning" ? "" : "warning"))}
          loading={loading}
        />
        <StatTile
          label={t("dash.status.error")}
          value={errorCount}
          active={statusFilter === "error"}
          dot="bg-red-500"
          onClick={() => setStatusFilter((f) => (f === "error" ? "" : "error"))}
          loading={loading}
        />
      </div>

      {error && (
        <div className="mb-6 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-2sm text-destructive">
          {error}
        </div>
      )}

      {loading ? (
        <div className="overflow-hidden rounded-xl border border-border bg-card">
          <div className="flex items-center justify-between border-b border-border px-6 py-4">
            <div className="h-8 w-40 animate-pulse rounded bg-secondary" />
            <div className="h-9 w-56 animate-pulse rounded bg-secondary" />
          </div>
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="border-b border-border px-6 py-4 last:border-0">
              <div className="h-6 animate-pulse rounded bg-secondary" />
            </div>
          ))}
        </div>
      ) : sources.length === 0 ? (
        <div className="rounded-xl border border-border bg-card px-5 py-16 text-center">
          <svg className="mx-auto h-14 w-14 text-muted-foreground/20" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M20 13V6a2 2 0 00-2-2H6a2 2 0 00-2 2v7m16 0v5a2 2 0 01-2 2H6a2 2 0 01-2-2v-5m16 0h-2.586a1 1 0 00-.707.293l-2.414 2.414a1 1 0 01-.707.293h-3.172a1 1 0 01-.707-.293l-2.414-2.414A1 1 0 006.586 13H4" />
          </svg>
          <p className="mt-4 text-sm font-semibold text-foreground">{t("srcs.emptyTitle")}</p>
          <p className="mt-1.5 text-2sm text-muted-foreground">{t("srcs.emptySubtitle")}</p>
          {canWrite && (
            <button
              onClick={() => router.push("/sources/add")}
              className="mt-5 inline-flex items-center gap-2 rounded-lg bg-primary px-5 py-2.5 text-2sm font-medium text-primary-foreground hover:bg-primary/90"
            >
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
              </svg>
              {t("srcs.addFirst")}
            </button>
          )}
        </div>
      ) : (
        <SourcesTable
          sources={sources}
          projects={projects}
          onEdit={canWrite ? (source) => setEditTarget(source) : undefined}
          onDelete={canWrite ? (source) => setDeleteTarget(source) : undefined}
          onSync={canWrite ? handleSync : undefined}
          onGovernance={canWrite ? (source) => setGovernanceTarget(source) : undefined}
          onBulkSync={canWrite ? handleBulkSync : undefined}
          onBulkDelete={canWrite ? handleBulkDelete : undefined}
          statusFilter={statusFilter}
          onStatusFilterChange={setStatusFilter}
        />
      )}

      {governanceTarget && (
        <SourceGovernanceDialog
          source={governanceTarget}
          isAdmin={isAdmin}
          onClose={() => setGovernanceTarget(null)}
          onReconciled={(patch) => {
            const id = governanceTarget.id;
            setSources((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s)));
            // Removed documents change the count: read the list again.
            if (patch.lastReconcileDeleted) void fetchSources().then(setSources).catch(() => {});
          }}
          onSaved={(updated) => {
            setSources((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
            setGovernanceTarget(null);
          }}
        />
      )}

      {editTarget && (
        <SourceModal
          mode="edit"
          source={editTarget}
          onClose={() => { setEditTarget(null); setError(null); }}
          onSubmit={(_name, _type, _schedule, _config, _projectId) => handleEdit(_name, _schedule, _config, _projectId)}
        />
      )}

      {toast && (
        <div className={`fixed bottom-6 end-6 z-50 flex items-center gap-3 rounded-lg border px-4 py-3 shadow-lg ${
          toast.type === "error" ? "border-red-300 bg-red-50 text-red-700 dark:border-destructive/30 dark:bg-destructive/10 dark:text-destructive" :
          toast.type === "success" ? "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-green-500/30 dark:bg-green-500/10 dark:text-green-400" :
          "border-border bg-card text-card-foreground"
        }`}>
          {toast.type === "info" && (
            <svg className="h-5 w-5 animate-spin text-primary" fill="none" viewBox="0 0 24 24">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
            </svg>
          )}
          {toast.type === "success" && (
            <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
            </svg>
          )}
          {toast.type === "error" && (
            <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
            </svg>
          )}
          <span className="text-2sm">{toast.message}</span>
        </div>
      )}

      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="mx-4 w-full max-w-md rounded-xl border border-border bg-card p-6 shadow-xl">
            <h2 className="text-lg font-semibold text-card-foreground">{t("srcs.deleteHeading")}</h2>
            <p className="mt-2 text-2sm text-muted-foreground">
              {t("srcs.deleteConfirmPre")}<strong>{deleteTarget.name}</strong>{t("srcs.deleteConfirmPost")}
            </p>
            {deleteTarget.documentCount > 0 && (
              <p className="mt-2 text-2sm text-destructive">
                {t("srcs.deleteDocsWarn", { n: deleteTarget.documentCount })}
              </p>
            )}
            <div className="mt-6 flex justify-end gap-3">
              <button
                onClick={() => setDeleteTarget(null)}
                className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
              >
                {t("common.cancel")}
              </button>
              <button
                onClick={handleDelete}
                className="rounded-lg bg-destructive px-4 py-2 text-2sm font-medium text-destructive-foreground hover:opacity-90"
              >
                {t("common.delete")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Unified Add / Edit Modal
// ---------------------------------------------------------------------------

function SourceModal({
  mode,
  source,
  onClose,
  onSubmit,
}: {
  mode: "add" | "edit";
  source?: Source;
  onClose: () => void;
  onSubmit: (name: string, type: string, schedule: string, config: SourceConfig, projectId?: string) => void;
}) {
  const { t } = useI18n();
  const [name, setName] = useState(source?.name || "");
  const [type, setType] = useState<Source["type"]>(source?.type || "code");
  const [schedule, setSchedule] = useState(source?.schedule || "Every 1 hour");
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState(
    source?.projectIds?.[0] || ""
  );

  useEffect(() => {
    fetchProjects().then(setProjects);
  }, []);

  // GitHub config
  const [ghRepo, setGhRepo] = useState((source?.config?.repos || []).join(", ") || "");
  const [ghToken, setGhToken] = useState(source?.config?.token || "");

  // Custom config
  const [customUrls, setCustomUrls] = useState((source?.config?.urls || []).join("\n") || "");
  const [uploadedFiles, setUploadedFiles] = useState<{ name: string; id: string }[]>([]);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFileUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    const newFiles: { name: string; id: string }[] = [];
    for (const file of Array.from(files)) {
      try {
        const result = await uploadFile(file);
        newFiles.push({ name: file.name, id: result.id });
      } catch {
        // skip failed uploads silently
      }
    }
    setUploadedFiles((prev) => [...prev, ...newFiles]);
    setUploading(false);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  // Slack config
  const [slackTokenType, setSlackTokenType] = useState<"bot" | "user">(
    (source?.config as any)?.user_token ? "user" : "bot"
  );
  const [slackToken, setSlackToken] = useState(
    (source?.config as any)?.bot_token || (source?.config as any)?.user_token || ""
  );
  const [slackChannels, setSlackChannels] = useState(((source?.config as any)?.channels || []).join(", ") || "");

  // Wiki config
  const [wikiUrls, setWikiUrls] = useState((source?.config?.urls || []).join("\n") || "");

  // Test connection
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestConnectionResult | null>(null);

  // API integrations (Jira, Linear, Google Drive, Confluence, Notion) are
  // created on the Add Source page. This modal has no fields for them, so in
  // edit mode it carries their stored config through untouched instead of
  // rebuilding it as a URL list (which would wipe the connection settings).
  const storedProvider = (source?.config as any)?.provider as string | undefined;
  const storedPlatform = (source?.config as any)?.platform as string | undefined;
  const integrationLabel =
    mode === "edit" && type === "custom" && storedProvider && storedProvider !== "url"
      ? storedProvider.replace("_", " ")
      : mode === "edit" && type === "wiki" && storedPlatform && storedPlatform !== "urls"
        ? storedPlatform
        : null;

  const handleTestConnection = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const config = buildConfig();
      // With a source id the server fills redacted secrets from the vault.
      const result = await testConnection(type, config, mode === "edit" ? source?.id : undefined);
      setTestResult(result);
    } catch {
      setTestResult({ ok: false, error: t("srcs.test.unreachable") });
    }
    setTesting(false);
  };

  const buildConfig = (): SourceConfig => {
    if (integrationLabel) return (source?.config || {}) as SourceConfig;
    if (type === "code") {
      const repos = ghRepo.split(",").map(r => r.trim()).filter(Boolean);
      const config: SourceConfig = { repos };
      if (ghToken.trim()) config.token = ghToken.trim();
      return config;
    }
    if (type === "slack") {
      const tokenKey = slackTokenType === "user" ? "user_token" : "bot_token";
      return {
        [tokenKey]: slackToken.trim(),
        channels: slackChannels.split(",").map((c: string) => c.trim()).filter(Boolean),
      };
    }
    if (type === "wiki") {
      return {
        urls: wikiUrls.split("\n").map(u => u.trim()).filter(Boolean),
      };
    }
    const urls = customUrls.split("\n").map(u => u.trim()).filter(Boolean);
    const config: SourceConfig = { urls };
    if (uploadedFiles.length > 0) {
      config.tags = { uploaded_file_ids: uploadedFiles.map(f => f.id).join(",") };
    }
    return config;
  };

  const isValid = () => {
    if (!name.trim()) return false;
    if (integrationLabel) return true;
    if (type === "code" && !ghRepo.trim()) return false;
    if (type === "custom" && !customUrls.trim() && uploadedFiles.length === 0) return false;
    if (type === "slack" && !slackToken.trim()) return false;
    if (type === "wiki" && !wikiUrls.trim()) return false;
    return true;
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={onClose}>
      <div
        className="mx-4 w-full max-w-lg rounded-xl border border-border bg-card shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="border-b border-border px-6 py-4">
          <h2 className="text-lg font-semibold text-card-foreground">
            {mode === "add" ? t("srcs.modal.addTitle") : t("srcs.modal.editTitle")}
          </h2>
          <p className="mt-0.5 text-2xs text-muted-foreground">
            {mode === "add"
              ? t("srcs.modal.addSub")
              : t("srcs.modal.editSub")}
          </p>
        </div>

        {/* Body */}
        <div className="max-h-[60vh] space-y-5 overflow-y-auto px-6 py-5">
          {/* Name */}
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">{t("srcs.modal.nameLabel")}</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t("srcs.modal.namePlaceholder")}
              className="form-input"
              autoFocus
            />
          </div>

          {/* Project */}
          {projects.length > 0 && (
            <div>
              <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                {t("srcs.modal.assignProject")}
                <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.modal.optional")}</span>
              </label>
              <select
                value={selectedProjectId}
                onChange={(e) => setSelectedProjectId(e.target.value)}
                className="form-input"
              >
                <option value="">{t("srcs.modal.noProject")}</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
              <p className="mt-1 text-2xs text-muted-foreground">
                {t("srcs.modal.assignHint")}
              </p>
            </div>
          )}

          {/* Type */}
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">{t("srcs.modal.typeLabel")}</label>
            {mode === "edit" ? (
              <div className="flex items-center gap-2 rounded-lg border border-border bg-secondary/50 px-3 py-2.5">
                {type === "code" ? <GitHubIcon /> : <CustomIcon />}
                <span className="text-2sm text-foreground">
                  {type === "code" ? t("srcs.type.github") : type === "slack" ? t("srcs.type.slack") : type === "wiki" ? t("srcs.type.wiki") : t("srcs.type.customFull")}
                </span>
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-3">
                <TypeCard
                  selected={type === "code"}
                  onClick={() => setType("code")}
                  icon={<GitHubIcon />}
                  title={t("srcs.type.github")}
                  desc={t("srcs.type.githubDesc")}
                />
                <TypeCard
                  selected={type === "slack"}
                  onClick={() => setType("slack")}
                  icon={<SlackIcon />}
                  title={t("srcs.type.slack")}
                  desc={t("srcs.type.slackDesc")}
                />
                <TypeCard
                  selected={type === "custom"}
                  onClick={() => setType("custom")}
                  icon={<CustomIcon />}
                  title={t("srcs.type.custom")}
                  desc={t("srcs.type.customDesc")}
                />
                <TypeCard
                  selected={type === "wiki"}
                  onClick={() => setType("wiki")}
                  icon={<WikiIcon />}
                  title={t("srcs.type.wiki")}
                  desc={t("srcs.type.wikiDesc")}
                />
              </div>
            )}
          </div>

          {/* Config section based on type */}
          <div className="rounded-lg border border-border bg-secondary/30 p-4 space-y-4">
            <p className="text-2xs font-medium uppercase tracking-wider text-muted-foreground">
              {type === "code" ? t("srcs.cfg.github") : type === "slack" ? t("srcs.cfg.slack") : type === "wiki" ? t("srcs.cfg.wiki") : t("srcs.cfg.content")}
            </p>

            {type === "code" && (
              <>
                <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {t("srcs.gh.repo")}
                    <span className="ml-1 text-destructive">*</span>
                  </label>
                  <input
                    type="text"
                    value={ghRepo}
                    onChange={(e) => setGhRepo(e.target.value)}
                    placeholder={t("srcs.gh.repoPlaceholder")}
                    className="form-input"
                  />
                  <p className="mt-1 text-2xs text-muted-foreground">
                    {t("srcs.gh.repoHint")}
                  </p>
                </div>
                <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {t("srcs.gh.token")}
                    <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.gh.tokenOptional")}</span>
                  </label>
                  <input
                    type="password"
                    value={ghToken}
                    onChange={(e) => setGhToken(e.target.value)}
                    placeholder="ghp_xxxxxxxxxxxxxxxxxxxx"
                    className="form-input"
                  />
                </div>
              </>
            )}

            {type === "slack" && (
              <>
                <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {t("srcs.sl.tokenType")}
                  </label>
                  <div className="mt-1 flex gap-2">
                    <button
                      type="button"
                      onClick={() => setSlackTokenType("bot")}
                      className={`flex-1 rounded-lg border px-3 py-2 text-2sm font-medium transition-colors ${
                        slackTokenType === "bot"
                          ? "border-primary bg-primary/10 text-primary"
                          : "border-border bg-muted/30 text-muted-foreground hover:bg-muted/50"
                      }`}
                    >
                      {t("srcs.sl.botToken")}
                      <span className="ml-1 text-2xs opacity-60">xoxb-</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setSlackTokenType("user")}
                      className={`flex-1 rounded-lg border px-3 py-2 text-2sm font-medium transition-colors ${
                        slackTokenType === "user"
                          ? "border-primary bg-primary/10 text-primary"
                          : "border-border bg-muted/30 text-muted-foreground hover:bg-muted/50"
                      }`}
                    >
                      {t("srcs.sl.userToken")}
                      <span className="ml-1 text-2xs opacity-60">xoxp-</span>
                    </button>
                  </div>
                  <p className="mt-1 text-2xs text-muted-foreground">
                    {slackTokenType === "bot"
                      ? t("srcs.sl.botHint")
                      : t("srcs.sl.userHint")}
                  </p>
                </div>
                <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {slackTokenType === "bot" ? t("srcs.sl.botOauth") : t("srcs.sl.userOauth")}
                    <span className="ml-1 text-destructive">*</span>
                  </label>
                  <input
                    type="password"
                    value={slackToken}
                    onChange={(e) => setSlackToken(e.target.value)}
                    placeholder={slackTokenType === "bot" ? "xoxb-..." : "xoxp-..."}
                    className="form-input"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {t("srcs.sl.channels")}
                    <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.sl.commaSep")}</span>
                  </label>
                  <input
                    type="text"
                    value={slackChannels}
                    onChange={(e) => setSlackChannels(e.target.value)}
                    placeholder="C01234567, C89012345"
                    className="form-input"
                  />
                  <p className="mt-1 text-2xs text-muted-foreground">
                    {t("srcs.sl.channelHint")}
                  </p>
                </div>
              </>
            )}

            {integrationLabel && (
              <div className="rounded-lg border border-border bg-muted/30 px-4 py-3 text-2sm text-muted-foreground">
                <p className="font-medium capitalize text-card-foreground">{integrationLabel}</p>
                <p className="mt-1 text-2xs">{t("srcs.integration.keptNote")}</p>
              </div>
            )}

            {type === "wiki" && !integrationLabel && (
              <div>
                <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                  {t("srcs.wiki.urls")}
                  <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.onePerLine")}</span>
                </label>
                <textarea
                  value={wikiUrls}
                  onChange={(e) => setWikiUrls(e.target.value)}
                  placeholder={"https://wiki.example.com/space/page\nhttps://docs.example.com"}
                  rows={3}
                  className="form-input resize-y font-mono text-2xs"
                />
              </div>
            )}

            {type === "custom" && !integrationLabel && (
              <>
                <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {t("srcs.custom.urls")}
                    <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.onePerLine")}</span>
                  </label>
                  <textarea
                    value={customUrls}
                    onChange={(e) => setCustomUrls(e.target.value)}
                    placeholder={"https://docs.example.com/guide\nhttps://example.com/faq"}
                    rows={3}
                    className="form-input resize-y font-mono text-2xs"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {t("srcs.custom.upload")}
                    <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.custom.uploadHint")}</span>
                  </label>
                  <div
                    className={`relative flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-6 transition-colors ${
                      uploading ? "border-primary/50 bg-primary/5" : "border-border hover:border-primary/40 hover:bg-secondary/30"
                    }`}
                    onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); }}
                    onDrop={(e) => { e.preventDefault(); e.stopPropagation(); handleFileUpload(e.dataTransfer.files); }}
                    onClick={() => fileInputRef.current?.click()}
                  >
                    <input
                      ref={fileInputRef}
                      type="file"
                      multiple
                      accept=".md,.txt,.pdf,.csv,.json,.html,.doc,.docx,.rst,.yaml,.yml,.xml,.tsx,.ts,.jsx,.js,.py,.go,.rs,.java,.rb,.c,.cpp,.h"
                      className="hidden"
                      onChange={(e) => handleFileUpload(e.target.files)}
                    />
                    {uploading ? (
                      <div className="flex items-center gap-2 text-2sm text-primary">
                        <svg className="h-5 w-5 animate-spin" fill="none" viewBox="0 0 24 24">
                          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                        </svg>
                        {t("srcs.custom.uploading")}
                      </div>
                    ) : (
                      <>
                        <svg className="mb-2 h-8 w-8 text-muted-foreground/40" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5m-13.5-9L12 3m0 0 4.5 4.5M12 3v13.5" />
                        </svg>
                        <p className="text-2sm text-muted-foreground">
                          {t("srcs.custom.dropPre")}<span className="font-medium text-primary">{t("srcs.custom.browse")}</span>
                        </p>
                        <p className="mt-1 text-2xs text-muted-foreground/60">
                          {t("srcs.custom.supports")}
                        </p>
                      </>
                    )}
                  </div>
                  {uploadedFiles.length > 0 && (
                    <ul className="mt-2 space-y-1">
                      {uploadedFiles.map((f) => (
                        <li key={f.id} className="flex items-center justify-between rounded-md bg-secondary/50 px-3 py-1.5">
                          <span className="truncate text-2sm text-foreground">{f.name}</span>
                          <button
                            type="button"
                            onClick={(e) => { e.stopPropagation(); setUploadedFiles((prev) => prev.filter((x) => x.id !== f.id)); }}
                            className="ml-2 shrink-0 text-muted-foreground hover:text-destructive"
                          >
                            <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                            </svg>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                {!customUrls.trim() && uploadedFiles.length === 0 && (
                  <p className="text-2xs text-amber-600 dark:text-amber-400">{t("srcs.custom.provideOne")}</p>
                )}
              </>
            )}
          </div>

          {/* Test Connection Result */}
          {testResult && (
            <div className={`rounded-lg border p-3 text-2sm ${
              testResult.ok
                ? "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-300"
                : "border-red-300 bg-red-50 text-red-800 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300"
            }`}>
              <div className="flex items-center gap-2 font-medium">
                {testResult.ok ? (
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                  </svg>
                ) : (
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                  </svg>
                )}
                {testResult.ok ? t("srcs.test.ok") : t("srcs.test.fail")}
              </div>
              {testResult.error && <p className="mt-1 text-2xs">{testResult.error}</p>}
              {testResult.team && <p className="mt-1 text-2xs">{t("srcs.test.workspace", { team: testResult.team, bot: testResult.bot_user ?? "" })}</p>}
              {testResult.channels && testResult.channels.length > 0 && (
                <ul className="mt-1 space-y-0.5 text-2xs">
                  {testResult.channels.map((ch) => (
                    <li key={ch.channel} className="flex items-center gap-1.5">
                      <span className={`inline-block h-1.5 w-1.5 rounded-full ${ch.ok ? "bg-emerald-500" : "bg-red-500"}`} />
                      {ch.channel}: {ch.ok ? t("srcs.test.accessible") : ch.error}
                    </li>
                  ))}
                </ul>
              )}
              {testResult.repos && testResult.repos.length > 0 && (
                <ul className="mt-1 space-y-0.5 text-2xs">
                  {testResult.repos.map((r) => (
                    <li key={r.repo} className="flex items-center gap-1.5">
                      <span className={`inline-block h-1.5 w-1.5 rounded-full ${r.ok ? "bg-emerald-500" : "bg-red-500"}`} />
                      {r.repo}: {r.ok ? t("srcs.test.accessible") : r.error}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* Sync Schedule */}
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">{t("srcs.sched.label")}</label>
            <select value={schedule} onChange={(e) => setSchedule(e.target.value)} className="form-input">
              <option value="Every 15 min">{t("srcs.sched.m15")}</option>
              <option value="Every 30 min">{t("srcs.sched.m30")}</option>
              <option value="Every 1 hour">{t("srcs.sched.h1")}</option>
              <option value="Every 6 hours">{t("srcs.sched.h6")}</option>
              <option value="Every 24 hours">{t("srcs.sched.daily")}</option>
              <option value="Manual">{t("srcs.sched.manual")}</option>
            </select>
            <p className="mt-1 text-2xs text-muted-foreground">
              {t("srcs.sched.hint")}
            </p>
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-border px-6 py-4">
          <button
            onClick={handleTestConnection}
            disabled={!isValid() || testing}
            className="inline-flex items-center gap-2 rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary disabled:opacity-50"
          >
            {testing ? (
              <svg className="h-4 w-4 animate-spin" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
            ) : (
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M9.348 14.652a3.75 3.75 0 0 1 0-5.304m5.304 0a3.75 3.75 0 0 1 0 5.304m-7.425 2.121a6.75 6.75 0 0 1 0-9.546m9.546 0a6.75 6.75 0 0 1 0 9.546M5.106 18.894c-3.808-3.807-3.808-9.98 0-13.788m13.788 0c3.808 3.808 3.808 9.981 0 13.788M12 12h.008v.008H12V12Zm.375 0a.375.375 0 1 1-.75 0 .375.375 0 0 1 .75 0Z" />
              </svg>
            )}
            {testing ? t("srcs.testing") : t("srcs.testConnection")}
          </button>
          <div className="flex gap-3">
            <button
              onClick={onClose}
              className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
            >
              {t("common.cancel")}
            </button>
            <button
              onClick={() => isValid() && onSubmit(name.trim(), type, schedule, buildConfig(), selectedProjectId || undefined)}
              disabled={!isValid()}
              className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
            >
              {mode === "add" ? t("srcs.createSource") : t("common.saveChanges")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function TypeCard({
  selected,
  onClick,
  icon,
  title,
  desc,
}: {
  selected: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  title: string;
  desc: string;
}) {
  return (
    <button
      onClick={onClick}
      className={`flex flex-col items-center gap-2 rounded-lg border p-4 text-center transition-colors ${
        selected
          ? "border-primary bg-primary/10 text-primary"
          : "border-border bg-card text-muted-foreground hover:border-muted-foreground/30 hover:bg-secondary/50"
      }`}
    >
      {icon}
      <span className="text-2sm font-medium">{title}</span>
      <span className="text-2xs opacity-70">{desc}</span>
    </button>
  );
}

function StatTile({
  label,
  value,
  active,
  dot,
  onClick,
  loading,
}: {
  label: string;
  value: number;
  active: boolean;
  dot: string;
  onClick: () => void;
  loading: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={loading}
      aria-pressed={active}
      className={`flex flex-col gap-1 rounded-xl border bg-card p-4 text-left transition-colors disabled:cursor-default ${
        active ? "border-primary ring-1 ring-primary" : "border-border hover:border-muted-foreground/30 hover:bg-secondary/40"
      }`}
    >
      <span className="flex items-center gap-1.5 text-2xs font-medium uppercase tracking-wider text-muted-foreground">
        <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
        {label}
      </span>
      {loading ? (
        <span className="mt-0.5 h-7 w-10 animate-pulse rounded bg-secondary" />
      ) : (
        <span className="text-2xl font-semibold tracking-tight text-card-foreground">{value}</span>
      )}
    </button>
  );
}

function GitHubIcon() {
  return (
    <svg className="h-6 w-6" viewBox="0 0 24 24" fill="currentColor">
      <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z" />
    </svg>
  );
}

function CustomIcon() {
  return (
    <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
    </svg>
  );
}

function SlackIcon() {
  return (
    <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M7.5 8.25h9m-9 3H12m-9.75 1.51c0 1.6 1.123 2.994 2.707 3.227 1.129.166 2.27.293 3.423.379.35.026.67.21.865.501L12 21l2.755-4.133a1.14 1.14 0 0 1 .865-.501 48.172 48.172 0 0 0 3.423-.379c1.584-.233 2.707-1.626 2.707-3.228V6.741c0-1.602-1.123-2.995-2.707-3.228A48.394 48.394 0 0 0 12 3c-2.392 0-4.744.175-7.043.513C3.373 3.746 2.25 5.14 2.25 6.741v6.018Z" />
    </svg>
  );
}

function WikiIcon() {
  return (
    <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M12 6.042A8.967 8.967 0 0 0 6 3.75c-1.052 0-2.062.18-3 .512v14.25A8.987 8.987 0 0 1 6 18c2.305 0 4.408.867 6 2.292m0-14.25a8.966 8.966 0 0 1 6-2.292c1.052 0 2.062.18 3 .512v14.25A8.987 8.987 0 0 0 18 18a8.967 8.967 0 0 0-6 2.292m0-14.25v14.25" />
    </svg>
  );
}
