"use client";

import { Suspense, useState, useEffect, useCallback, useRef } from "react";
import { useSearchParams } from "next/navigation";
import {
  fetchApiKeys,
  createApiKey,
  revokeApiKey,
  fetchAuditLog,
  fetchMe,
  updateMe,
  fetchProjects,
  type CurrentUser,
  type ApiKeyInfo,
  type AuditLogEntry,
} from "@/lib/api";
import { useI18n, type TFunc } from "@/lib/i18n";
import { MemoryPanel } from "@/components/MemoryPanel";

const ACTIVITY_PAGE_SIZE = 20;

const TIMEZONE_LABELS: Record<string, string> = {
  "America/New_York": "Eastern (UTC-5)",
  "America/Chicago": "Central (UTC-6)",
  "America/Denver": "Mountain (UTC-7)",
  "America/Los_Angeles": "Pacific (UTC-8)",
  "Europe/London": "London (UTC+0)",
  "Europe/Berlin": "Berlin (UTC+1)",
  "Asia/Tokyo": "Tokyo (UTC+9)",
};

function formatTimeAgo(isoDate: string, t: TFunc): string {
  const diff = Date.now() - new Date(isoDate).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return t("adm.justNow");
  if (mins < 60) return t("time.minutesAgo", { n: mins });
  const hours = Math.floor(mins / 60);
  if (hours < 24) return t("time.hoursAgo", { n: hours });
  const days = Math.floor(hours / 24);
  return t("time.daysAgo", { n: days });
}

function formatTimestamp(isoDate: string, t: TFunc): string {
  const d = new Date(isoDate);
  const today = new Date();
  const isToday = d.toDateString() === today.toDateString();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  const isYesterday = d.toDateString() === yesterday.toDateString();
  const time = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  if (isToday) return t("prof.todayAt", { time });
  if (isYesterday) return t("prof.yesterdayAt", { time });
  return `${d.toLocaleDateString(undefined, { month: "short", day: "numeric" })}, ${time}`;
}

function actionLabel(action: string, t: TFunc): string {
  const known = ["query","create_source","create_project","update_settings","create_key","revoke_key","delete_source","delete_project","update_source","sync_source"];
  return known.includes(action) ? t("prof.action." + action) : action.replace(/_/g, " ");
}

function actionDetail(item: AuditLogEntry): string {
  if (item.action === "query" && item.details?.query) return `"${String(item.details.query)}"`;
  return item.resource || "";
}

function ActionIcon({ action }: { action: string }) {
  const common = { strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  return (
    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.75}>
      {action === "query" ? (
        <path {...common} d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
      ) : action.startsWith("create") ? (
        <path {...common} d="M12 4.5v15m7.5-7.5h-15" />
      ) : action.startsWith("delete") || action.startsWith("revoke") ? (
        <path {...common} d="M6 18 18 6M6 6l12 12" />
      ) : (
        <path {...common} d="M9.594 3.94c.09-.542.56-.94 1.11-.94h2.593c.55 0 1.02.398 1.11.94l.213 1.281c.063.374.313.686.645.87.074.04.147.083.22.127.325.196.72.257 1.075.124l1.217-.456a1.125 1.125 0 0 1 1.37.49l1.296 2.247a1.125 1.125 0 0 1-.26 1.431l-1.003.827c-.293.241-.438.613-.43.992a7.723 7.723 0 0 1 0 .255c-.008.378.137.75.43.991l1.004.827c.424.35.534.954.26 1.43l-1.298 2.247a1.125 1.125 0 0 1-1.369.491l-1.217-.456c-.355-.133-.75-.072-1.076.124a6.47 6.47 0 0 1-.22.128c-.331.183-.581.495-.644.869l-.213 1.281c-.09.543-.56.94-1.11.94h-2.594c-.55 0-1.019-.398-1.11-.94l-.213-1.281c-.062-.374-.312-.686-.644-.87a6.52 6.52 0 0 1-.22-.127c-.325-.196-.72-.257-1.076-.124l-1.217.456a1.125 1.125 0 0 1-1.369-.49l-1.297-2.247a1.125 1.125 0 0 1 .26-1.431l1.004-.827c.292-.24.437-.613.43-.991a6.932 6.932 0 0 1 0-.255c.007-.38-.138-.751-.43-.992l-1.004-.827a1.125 1.125 0 0 1-.26-1.43l1.297-2.247a1.125 1.125 0 0 1 1.37-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.22-.128.332-.183.582-.495.644-.869l.214-1.28Z" />
      )}
    </svg>
  );
}

export default function ProfilePage() {
  return (
    <Suspense>
      <ProfileContent />
    </Suspense>
  );
}

function ProfileContent() {
  const { t } = useI18n();
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab");
  const validTabs = ["profile", "api-keys", "memory", "activity"] as const;
  type Tab = typeof validTabs[number];
  const paramTab = validTabs.includes(tabParam as Tab) ? (tabParam as Tab) : "profile";
  const [activeTab, setActiveTab] = useState<Tab>(paramTab);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Profile state
  const [me, setMe] = useState<CurrentUser | null>(null);
  const [name, setName] = useState("");
  const [timezone, setTimezone] = useState("Europe/Berlin");
  const [defaultProject, setDefaultProject] = useState("");
  const [resultsPerQuery, setResultsPerQuery] = useState(10);
  const [projects, setProjects] = useState<{ id: string; name: string }[]>([]);

  useEffect(() => {
    fetchMe().then((u) => {
      if (!u) return;
      setMe(u);
      setName(u.name);
      setTimezone(u.preferences.timezone || "Europe/Berlin");
      setDefaultProject(u.preferences.default_project_id || "");
      setResultsPerQuery(u.preferences.results_per_query || 10);
    });
    fetchProjects().then((p) => setProjects(p.map((x) => ({ id: x.id, name: x.name })))).catch(() => undefined);
    // Load key count up front so the hero stat is populated regardless of tab.
    fetchApiKeys().then(setApiKeys).catch(() => undefined);
  }, []);

  const initials = (me?.name || "U")
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
  const memberSince = me?.created_at
    ? new Date(me.created_at).toLocaleDateString(undefined, { month: "short", year: "numeric" })
    : "";
  const memberSinceFull = me?.created_at
    ? new Date(me.created_at).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" })
    : "—";
  const roleLabel = me ? t("role." + me.role) : "";
  const defaultProjectName = defaultProject
    ? projects.find((p) => p.id === defaultProject)?.name || "—"
    : t("proj.all");

  // API Keys state
  const [apiKeys, setApiKeys] = useState<ApiKeyInfo[]>([]);
  const [keysLoading, setKeysLoading] = useState(false);
  const [newKeyName, setNewKeyName] = useState("");
  const [showCreateKey, setShowCreateKey] = useState(false);
  const [createdKey, setCreatedKey] = useState<string | null>(null);

  // Activity state — most recent page only
  const [activity, setActivity] = useState<AuditLogEntry[]>([]);
  const [activityLoading, setActivityLoading] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [activityYear, setActivityYear] = useState<number | "all">("all");
  const activityStarted = useRef(false);

  useEffect(() => {
    setActiveTab(paramTab);
  }, [paramTab]);

  const loadApiKeys = useCallback(async () => {
    setKeysLoading(true);
    const keys = await fetchApiKeys();
    setApiKeys(keys);
    setKeysLoading(false);
  }, []);

  // Fetch the latest page. `silent` skips the spinner for background auto-refresh.
  const refreshActivity = useCallback(async (silent = false) => {
    if (!silent) setActivityLoading(true);
    try {
      const entries = await fetchAuditLog(ACTIVITY_PAGE_SIZE, 0);
      setActivity(entries);
    } finally {
      if (!silent) setActivityLoading(false);
    }
  }, []);

  const startActivity = useCallback(async () => {
    if (activityStarted.current) return;
    activityStarted.current = true;
    await refreshActivity(false);
  }, [refreshActivity]);

  useEffect(() => {
    if (activeTab === "api-keys" && apiKeys.length === 0) loadApiKeys();
    if (activeTab === "activity") startActivity();
  }, [activeTab, loadApiKeys, startActivity, apiKeys.length]);

  // Auto refresh: silently re-pull the latest activity every 15s while enabled.
  useEffect(() => {
    if (activeTab !== "activity" || !autoRefresh) return;
    const id = setInterval(() => refreshActivity(true), 15000);
    return () => clearInterval(id);
  }, [activeTab, autoRefresh, refreshActivity]);

  const activityYears = Array.from(
    new Set(activity.map((a) => new Date(a.created_at).getFullYear())),
  ).sort((a, b) => b - a);
  const visibleActivity =
    activityYear === "all"
      ? activity
      : activity.filter((a) => new Date(a.created_at).getFullYear() === activityYear);

  const handleSave = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      const updated = await updateMe({
        name: name.trim() || undefined,
        preferences: {
          timezone,
          default_project_id: defaultProject || undefined,
          results_per_query: resultsPerQuery,
        },
      });
      setMe(updated);
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : t("prof.saveFailed"));
    } finally {
      setSaving(false);
    }
  };

  const handleCreateKey = async () => {
    if (!newKeyName.trim()) return;
    try {
      const result = await createApiKey(newKeyName.trim());
      setCreatedKey(result.key);
      setNewKeyName("");
      setShowCreateKey(false);
      await loadApiKeys();
    } catch {
      alert(t("prof.keyCreateFail"));
    }
  };

  const handleRevokeKey = async (id: string) => {
    try {
      await revokeApiKey(id);
      await loadApiKeys();
    } catch {
      alert(t("prof.keyRevokeFail"));
    }
  };

  const tabs = [
    { id: "profile" as const, label: t("header.profile") },
    { id: "api-keys" as const, label: t("header.apiKeys") },
    { id: "memory" as const, label: t("mem.title") },
    { id: "activity" as const, label: t("prof.tab.activity") },
  ];

  const stats = [
    { label: t("nav.projects"), value: projects.length },
    { label: t("header.apiKeys"), value: apiKeys.length },
    { label: t("prof.memberSince"), value: memberSince || "—" },
  ];

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Hero */}
      <div className="overflow-hidden rounded-xl border border-border bg-card">
        <div className="h-24 bg-gradient-to-r from-primary/90 via-primary to-primary/70 sm:h-28" />
        <div className="px-6 pb-6">
          <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
            {/* Identity: avatar overlaps the banner, text sits below it */}
            <div className="flex items-end gap-4">
              <div className="-mt-12 flex h-24 w-24 shrink-0 items-center justify-center rounded-full bg-primary text-3xl font-bold text-primary-foreground ring-4 ring-card">
                {initials}
              </div>
              <div className="min-w-0 pb-1">
                <h1 className="truncate text-xl font-semibold tracking-tight text-card-foreground">{me?.name || "…"}</h1>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                  <span className="inline-flex items-center gap-1.5 text-2sm text-muted-foreground">
                    <svg className="h-4 w-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.75}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M21.75 6.75v10.5a2.25 2.25 0 0 1-2.25 2.25h-15a2.25 2.25 0 0 1-2.25-2.25V6.75m19.5 0A2.25 2.25 0 0 0 19.5 4.5h-15a2.25 2.25 0 0 0-2.25 2.25m19.5 0v.243a2.25 2.25 0 0 1-1.07 1.916l-7.5 4.615a2.25 2.25 0 0 1-2.36 0L3.32 8.91a2.25 2.25 0 0 1-1.07-1.916V6.75" />
                    </svg>
                    {me?.email || ""}
                  </span>
                  {roleLabel && (
                    <span className="inline-flex items-center rounded-md bg-primary/10 px-2.5 py-1 text-2xs font-medium text-primary">
                      {roleLabel}
                    </span>
                  )}
                </div>
              </div>
            </div>

            {/* Stats — sit in the white zone, right-aligned on wide screens */}
            <div className="flex flex-wrap gap-2">
              {stats.map((s) => (
                <div key={s.label} className="flex-1 rounded-lg border border-border bg-background px-4 py-2.5 text-center lg:min-w-[104px] lg:flex-none">
                  <div className="text-base font-semibold text-card-foreground">{s.value}</div>
                  <div className="mt-0.5 text-2xs text-muted-foreground">{s.label}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Tabs (Metronic underline menu) */}
      <div className="border-b border-border">
        <div className="flex gap-6">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`-mb-px border-b-2 px-1 pb-3 text-2sm font-medium transition-colors ${
                activeTab === tab.id
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Profile tab */}
      {activeTab === "profile" && (
        <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
          {/* Personal Info summary */}
          <div className="rounded-xl border border-border bg-card">
            <div className="border-b border-border px-6 py-4">
              <h2 className="text-sm font-semibold text-card-foreground">{t("prof.personalInfo")}</h2>
            </div>
            <dl className="divide-y divide-border">
              {[
                { label: t("common.name"), value: me?.name || "—" },
                { label: t("common.email"), value: me?.email || "—" },
                { label: t("common.role"), value: roleLabel || "—" },
                { label: t("prof.timezone"), value: TIMEZONE_LABELS[timezone] || timezone },
                { label: t("prof.defaultProject"), value: defaultProjectName },
                { label: t("prof.memberSince"), value: memberSinceFull },
              ].map((row) => (
                <div key={row.label} className="flex items-start justify-between gap-4 px-6 py-3">
                  <dt className="text-2sm text-muted-foreground">{row.label}</dt>
                  <dd className="text-end text-2sm font-medium text-card-foreground">{row.value}</dd>
                </div>
              ))}
            </dl>
          </div>

          {/* Editable form */}
          <div className="space-y-6">
            <div className="rounded-xl border border-border bg-card">
              <div className="border-b border-border px-6 py-4">
                <h2 className="text-sm font-semibold text-card-foreground">{t("prof.personalInformation")}</h2>
                <p className="mt-0.5 text-2xs text-muted-foreground">{t("prof.personalInfoSub")}</p>
              </div>
              <div className="space-y-5 px-6 py-5">
                <div className="grid gap-1.5 sm:grid-cols-[180px_1fr] sm:items-center">
                  <label className="text-2sm font-medium text-card-foreground">{t("prof.fullName")}</label>
                  <input type="text" value={name} onChange={(e) => setName(e.target.value)} className="form-input" />
                </div>
                <div className="grid gap-1.5 sm:grid-cols-[180px_1fr] sm:items-center">
                  <label className="text-2sm font-medium text-card-foreground">{t("common.email")}</label>
                  <input type="email" value={me?.email || ""} readOnly disabled className="form-input opacity-70" title={t("prof.emailManaged")} />
                </div>
                <div className="grid gap-1.5 sm:grid-cols-[180px_1fr] sm:items-center">
                  <label className="text-2sm font-medium text-card-foreground">{t("common.role")}</label>
                  <div className="flex h-10 items-center">
                    <span className="inline-flex items-center rounded-md bg-primary/10 px-2.5 py-1 text-2xs font-medium text-primary">
                      {roleLabel || t("prof.notSet")}
                    </span>
                  </div>
                </div>
                <div className="grid gap-1.5 sm:grid-cols-[180px_1fr] sm:items-center">
                  <label className="text-2sm font-medium text-card-foreground">{t("prof.timezone")}</label>
                  <select value={timezone} onChange={(e) => setTimezone(e.target.value)} className="form-input">
                    {Object.entries(TIMEZONE_LABELS).map(([tz, label]) => (
                      <option key={tz} value={tz}>{label}</option>
                    ))}
                  </select>
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-border bg-card">
              <div className="border-b border-border px-6 py-4">
                <h2 className="text-sm font-semibold text-card-foreground">{t("prof.preferences")}</h2>
                <p className="mt-0.5 text-2xs text-muted-foreground">{t("prof.preferencesSub")}</p>
              </div>
              <div className="space-y-5 px-6 py-5">
                <div className="grid gap-1.5 sm:grid-cols-[180px_1fr] sm:items-center">
                  <label className="text-2sm font-medium text-card-foreground">{t("prof.defaultProjectLabel")}</label>
                  <select value={defaultProject} onChange={(e) => setDefaultProject(e.target.value)} className="form-input">
                    <option value="">{t("proj.all")}</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </div>
                <div className="grid gap-1.5 sm:grid-cols-[180px_1fr] sm:items-center">
                  <label className="text-2sm font-medium text-card-foreground">{t("prof.resultsPerQuery")}</label>
                  <select value={resultsPerQuery} onChange={(e) => setResultsPerQuery(Number(e.target.value))} className="form-input">
                    <option value={5}>5</option>
                    <option value={10}>10</option>
                    <option value={20}>20</option>
                    <option value={50}>50</option>
                  </select>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-end gap-3">
              {saveError && <p className="text-2sm text-destructive">{saveError}</p>}
              <button
                onClick={handleSave}
                disabled={saving || !me}
                className={`inline-flex items-center gap-2 rounded-lg px-6 py-2.5 text-2sm font-medium text-primary-foreground shadow-lg transition-all disabled:opacity-60 ${
                  saved ? "bg-success" : "bg-primary hover:opacity-90"
                }`}
              >
                {saved ? (
                  <>
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" />
                    </svg>
                    {t("prof.saved")}
                  </>
                ) : saving ? (
                  t("common.saving")
                ) : (
                  t("common.saveChanges")
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* API Keys tab */}
      {activeTab === "api-keys" && (
        <div className="space-y-6">
          {createdKey && (
            <div className="rounded-lg border border-success/30 bg-success/10 px-4 py-3">
              <p className="text-2sm font-medium text-success">{t("prof.keyCreated")}</p>
              <code className="mt-1 block rounded bg-secondary px-3 py-2 text-2sm text-secondary-foreground">{createdKey}</code>
              <button onClick={() => setCreatedKey(null)} className="mt-2 text-2xs text-muted-foreground hover:underline">{t("prof.dismiss")}</button>
            </div>
          )}

          <div className="rounded-xl border border-border bg-card">
            <div className="flex items-center justify-between border-b border-border px-6 py-4">
              <div>
                <h2 className="text-sm font-semibold text-card-foreground">{t("header.apiKeys")}</h2>
                <p className="mt-0.5 text-2xs text-muted-foreground">{t("prof.keysSub")}</p>
              </div>
              <button
                onClick={() => setShowCreateKey(true)}
                className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90"
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                </svg>
                {t("prof.createKey")}
              </button>
            </div>

            {showCreateKey && (
              <div className="border-b border-border px-6 py-4">
                <div className="flex items-end gap-3">
                  <div className="flex-1">
                    <label className="mb-1.5 block text-2sm font-medium text-card-foreground">{t("prof.keyName")}</label>
                    <input
                      type="text"
                      value={newKeyName}
                      onChange={(e) => setNewKeyName(e.target.value)}
                      placeholder={t("prof.keyNamePlaceholder")}
                      className="form-input"
                      autoFocus
                    />
                  </div>
                  <button onClick={handleCreateKey} disabled={!newKeyName.trim()} className="rounded-lg bg-primary px-4 py-2.5 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50">{t("common.create")}</button>
                  <button onClick={() => { setShowCreateKey(false); setNewKeyName(""); }} className="rounded-lg border border-border px-4 py-2.5 text-2sm font-medium text-foreground hover:bg-secondary">{t("common.cancel")}</button>
                </div>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border">
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("common.name")}</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("prof.col.key")}</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("prof.col.lastUsed")}</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("prof.col.expires")}</th>
                    <th className="px-6 py-3 text-end text-2xs font-medium uppercase tracking-wider text-muted-foreground">{t("common.actions")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {keysLoading ? (
                    <tr><td colSpan={5} className="px-6 py-8 text-center text-2sm text-muted-foreground">{t("common.loading")}</td></tr>
                  ) : apiKeys.length === 0 ? (
                    <tr><td colSpan={5} className="px-6 py-8 text-center text-2sm text-muted-foreground">{t("prof.noKeys")}</td></tr>
                  ) : apiKeys.map((key) => (
                    <tr key={key.id}>
                      <td className="px-6 py-3.5">
                        <p className="text-2sm font-medium text-card-foreground">{key.name}</p>
                        <p className="text-2xs text-muted-foreground">{t("prof.createdAgo", { ago: formatTimeAgo(key.created_at, t) })}</p>
                      </td>
                      <td className="px-6 py-3.5">
                        <code className="rounded bg-secondary px-2 py-1 text-2xs text-secondary-foreground">{key.key_prefix}</code>
                      </td>
                      <td className="px-6 py-3.5 text-2sm text-muted-foreground">
                        {key.last_used_at ? formatTimeAgo(key.last_used_at, t) : t("adm.never")}
                      </td>
                      <td className="px-6 py-3.5 text-2sm text-muted-foreground">
                        {(() => {
                          if (!key.expires_at) return t("prof.noExpiry");
                          const days = Math.ceil((new Date(key.expires_at).getTime() - Date.now()) / 86_400_000);
                          const date = new Date(key.expires_at).toLocaleDateString();
                          if (days <= 0) return <span className="font-medium text-destructive">{t("prof.expired")}</span>;
                          if (days < 14) return <span className="font-medium text-warning">{t("prof.expiresSoon", { n: days })}</span>;
                          return date;
                        })()}
                      </td>
                      <td className="px-6 py-3.5 text-end">
                        <button onClick={() => handleRevokeKey(key.id)} className="text-2sm font-medium text-destructive hover:underline">{t("adm.revoke")}</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Activity tab — Metronic-style timeline with year rail */}
      {activeTab === "memory" && <MemoryPanel />}

      {activeTab === "activity" && (
        <div className="flex flex-col gap-5 lg:flex-row lg:gap-7">
          {/* Activity card */}
          <div className="grow rounded-xl border border-border bg-card">
            <div className="flex items-center justify-between border-b border-border px-6 py-4">
              <h2 className="text-sm font-semibold text-card-foreground">{t("prof.tab.activity")}</h2>
              <label className="inline-flex items-center gap-2 text-2xs font-medium text-muted-foreground">
                <span>
                  {t("prof.autoRefresh")} <span className="text-card-foreground">{autoRefresh ? t("prof.on") : t("prof.off")}</span>
                </span>
                <button
                  type="button"
                  role="switch"
                  aria-checked={autoRefresh}
                  aria-label={t("prof.autoRefreshAria")}
                  onClick={() => setAutoRefresh((v) => !v)}
                  className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${autoRefresh ? "bg-primary" : "bg-input"}`}
                >
                  <span
                    className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${autoRefresh ? "translate-x-4" : "translate-x-0.5"}`}
                  />
                </button>
              </label>
            </div>
            <div className="px-6 py-5">
              {activityLoading ? (
                <div className="py-8 text-center text-2sm text-muted-foreground">{t("common.loading")}</div>
              ) : visibleActivity.length === 0 ? (
                <div className="py-8 text-center text-2sm text-muted-foreground">{t("prof.noActivity")}</div>
              ) : (
                <div className="flex flex-col">
                  {visibleActivity.map((item, idx) => {
                    const isLast = idx === visibleActivity.length - 1;
                    const detail = actionDetail(item);
                    return (
                      <div key={item.id} className="relative flex items-start">
                        {/* Connector line (not on the last item) */}
                        {!isLast && (
                          <div className="absolute bottom-0 start-0 top-9 w-9 translate-x-1/2 border-s border-input" />
                        )}
                        {/* Neutral icon bullet (Metronic style) */}
                        <div className="relative z-10 flex size-9 shrink-0 items-center justify-center rounded-full border border-input bg-accent/60 text-secondary-foreground">
                          <ActionIcon action={item.action} />
                        </div>
                        {/* Content */}
                        <div className="grow ps-2.5 pb-7">
                          <div className="flex flex-col gap-0.5">
                            <div className="text-2sm text-foreground">
                              {actionLabel(item.action, t)}
                              {detail && (
                                <>
                                  {" "}
                                  <span className="font-medium text-primary">{detail}</span>
                                </>
                              )}
                            </div>
                            <span className="text-2xs text-muted-foreground">{formatTimestamp(item.created_at, t)}</span>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* All-time footer — resets a year filter back to the full recent list */}
              {activityYear !== "all" && (
                <div className="border-t border-border pt-4 text-center">
                  <button
                    onClick={() => setActivityYear("all")}
                    className="text-2sm font-medium text-primary underline decoration-dashed underline-offset-4 hover:opacity-80"
                  >
                    {t("prof.allTimeActivity")}
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* Year rail */}
          <aside className="shrink-0 lg:w-40">
            <div className="rounded-xl border border-border bg-card p-4">
              <button
                onClick={() => setActivityYear("all")}
                className={`mb-2 block w-full rounded-md px-3 py-1.5 text-start text-2sm font-medium transition-colors ${
                  activityYear === "all" ? "bg-primary/10 text-primary" : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {t("prof.allTime")}
              </button>
              <div className="flex flex-col gap-1">
                {activityYears.map((year) => (
                  <button
                    key={year}
                    onClick={() => setActivityYear(year)}
                    className={`block w-full rounded-md px-3 py-1.5 text-start text-2sm font-medium transition-colors ${
                      activityYear === year ? "bg-primary/10 text-primary" : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {year}
                  </button>
                ))}
              </div>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
