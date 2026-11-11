"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import OnboardingWizard from "@/components/OnboardingWizard";
import {
  fetchDashboardStats,
  fetchSources,
  fetchProjects,
  fetchAnalytics,
  fetchConversations,
  fetchMe,
  syncSource,
  type DashboardStats,
  type Source,
  type AnalyticsData,
  type ConversationSummary,
  type CurrentUser,
} from "@/lib/api";
import { sourceTypeMeta } from "@/lib/sourceType";
import { useI18n, type TFunc } from "@/lib/i18n";


function greeting(t: TFunc): string {
  const h = new Date().getHours();
  if (h < 12) return t("dash.greeting.morning");
  if (h < 18) return t("dash.greeting.afternoon");
  return t("dash.greeting.evening");
}

function timeAgo(iso: string, t: TFunc): string {
  if (!iso) return "";
  const diff = Math.max(0, Date.now() - new Date(iso).getTime());
  const m = Math.floor(diff / 60_000);
  if (m < 1) return t("time.justNow");
  if (m < 60) return t("time.minutesAgo", { n: m });
  const h = Math.floor(m / 60);
  if (h < 24) return t("time.hoursAgo", { n: h });
  return t("time.daysAgo", { n: Math.floor(h / 24) });
}

export default function Dashboard() {
  const router = useRouter();
  const { t } = useI18n();
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [analytics, setAnalytics] = useState<AnalyticsData | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [me, setMe] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const [question, setQuestion] = useState("");
  const [syncing, setSyncing] = useState<Set<string>>(new Set());

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    const [statsData, sourcesData, projects, analyticsData, convs, user] = await Promise.all([
      fetchDashboardStats(),
      fetchSources(),
      fetchProjects().catch(() => []),
      fetchAnalytics(7),
      fetchConversations(),
      fetchMe(),
    ]);
    setStats(statsData);
    setSources(sourcesData);
    setAnalytics(analyticsData);
    setConversations(convs.slice(0, 6));
    setMe(user);
    let onboardingDone = false;
    try { onboardingDone = localStorage.getItem("nexus-onboarding-complete") === "true"; } catch {}
    // The wizard creates a project and a source, which viewers aren't allowed to do.
    if (projects.length === 0 && sourcesData.length === 0 && !onboardingDone && user?.role !== "viewer") setShowOnboarding(true);
    setLoading(false);
  }, []);

  useEffect(() => {
    loadDashboard();
    const id = setInterval(() => {
      fetchSources().then(setSources).catch(() => undefined);
    }, 30_000);
    return () => clearInterval(id);
  }, [loadDashboard]);

  const totals = useMemo(() => {
    const documents = sources.reduce((sum, s) => sum + s.documentCount, 0);
    const healthy = sources.filter((s) => s.status === "healthy").length;
    const errors = sources.filter((s) => s.status === "error");
    const syncingNow = sources.filter((s) => s.status === "warning").length;
    return { documents, healthy, errors, syncingNow };
  }, [sources]);

  const volume = useMemo(() => {
    const days: { date: string; count: number; label: string }[] = [];
    const byDate = new Map((analytics?.query_volume || []).map((d) => [d.date, d.count]));
    for (let i = 6; i >= 0; i--) {
      const d = new Date();
      d.setDate(d.getDate() - i);
      const iso = d.toISOString().slice(0, 10);
      days.push({ date: iso, count: byDate.get(iso) ?? 0, label: d.toLocaleDateString(undefined, { weekday: "short" }) });
    }
    return days;
  }, [analytics]);
  const maxVolume = Math.max(1, ...volume.map((d) => d.count));

  const handleSync = async (id: string) => {
    setSyncing((s) => new Set(s).add(id));
    try {
      await syncSource(id);
      setTimeout(() => fetchSources().then(setSources).catch(() => undefined), 3000);
    } catch {
      // surfaced by status refresh
    } finally {
      setTimeout(() => setSyncing((s) => { const n = new Set(s); n.delete(id); return n; }), 3000);
    }
  };

  const ask = () => {
    const q = question.trim();
    if (q) router.push(`/query?q=${encodeURIComponent(q)}`);
  };

  if (showOnboarding) {
    return <OnboardingWizard onComplete={() => { setShowOnboarding(false); loadDashboard(); }} />;
  }

  const firstName = me?.name?.split(/\s+/)[0];

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      {/* Hero */}
      <div className="rounded-2xl border border-border bg-gradient-to-br from-primary/10 via-card to-card p-6 sm:p-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-foreground">
              {greeting(t)}{firstName ? `, ${firstName}` : ""}
            </h1>
            <p className="mt-1 text-2sm text-muted-foreground">
              {loading
                ? t("dash.hero.loading")
                : t("dash.hero.ready", { documents: totals.documents.toLocaleString(), sources: sources.length })}
            </p>
          </div>
          <div className="flex gap-2">
            {me?.role !== "viewer" && <QuickAction label={t("dash.addSource")} onClick={() => router.push("/sources")} icon="M12 4.5v15m7.5-7.5h-15" />}
            <QuickAction label={t("dash.projects")} onClick={() => router.push("/projects")} icon="M2.25 12.75V12A2.25 2.25 0 0 1 4.5 9.75h15A2.25 2.25 0 0 1 21.75 12v.75m-8.69-6.44-2.12-2.12a1.5 1.5 0 0 0-1.061-.44H4.5A2.25 2.25 0 0 0 2.25 6v12a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9a2.25 2.25 0 0 0-2.25-2.25h-5.379a1.5 1.5 0 0 1-1.06-.44Z" />
          </div>
        </div>
        <div className="mt-5 flex items-center gap-2 rounded-xl border border-border bg-background p-2 shadow-sm">
          <svg className="ml-2 h-5 w-5 shrink-0 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M7.5 8.25h9m-9 3H12m-9.75 1.51c0 1.6 1.123 2.994 2.707 3.227 1.087.16 2.185.283 3.293.369V21l4.076-4.076a1.526 1.526 0 0 1 1.037-.443 48.282 48.282 0 0 0 5.68-.494c1.584-.233 2.707-1.626 2.707-3.228V6.741c0-1.602-1.123-2.995-2.707-3.228A48.394 48.394 0 0 0 12 3c-2.392 0-4.744.175-7.043.513C3.373 3.746 2.25 5.14 2.25 6.741v6.018Z" />
          </svg>
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && ask()}
            placeholder={t("dash.askPlaceholder")}
            className="h-10 flex-1 bg-transparent text-sm text-foreground placeholder-muted-foreground focus:outline-none"
          />
          <button onClick={ask} disabled={!question.trim()} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-40">
            {t("dash.ask")}
          </button>
        </div>
      </div>

      {/* Attention banner */}
      {!loading && totals.errors.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/5 px-5 py-3">
          <div className="flex items-center gap-3">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-destructive/10 text-destructive">
              <svg className="h-4.5 w-4.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}><path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126ZM12 15.75h.007v.008H12v-.008Z" /></svg>
            </span>
            <div>
              <p className="text-2sm font-medium text-foreground">
                {t("dash.syncFailed", { n: totals.errors.length })}
              </p>
              <p className="text-2xs text-muted-foreground">{totals.errors.map((s) => s.name).join(", ")}</p>
            </div>
          </div>
          <button onClick={() => router.push("/sources")} className="text-2sm font-medium text-destructive hover:underline">{t("dash.reviewSources")}</button>
        </div>
      )}

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label={t("dash.stat.questions7d")} value={loading ? "…" : (analytics?.total_queries ?? 0)} sub={loading ? "" : t("dash.stat.today", { n: volume[6].count })}>
          <Sparkline data={volume.map((d) => d.count)} />
        </Stat>
        <Stat label={t("dash.stat.docsIndexed")} value={loading ? "…" : totals.documents} sub={loading ? "" : t("dash.stat.acrossSources", { n: sources.length })} />
        <Stat
          label={t("dash.stat.sourceHealth")}
          value={loading ? "…" : `${totals.healthy}/${sources.length}`}
          sub={loading ? "" : totals.errors.length ? t("dash.stat.failing", { n: totals.errors.length }) : totals.syncingNow ? t("dash.stat.syncing", { n: totals.syncingNow }) : t("dash.stat.allHealthy")}
          tone={totals.errors.length ? "danger" : "success"}
        />
        <Stat label={t("dash.stat.projects")} value={loading ? "…" : (stats?.totalProjects ?? 0)} sub={loading ? "" : t("dash.stat.projectsSub")} />
      </div>

      <div className="grid gap-6 xl:grid-cols-3">
        {/* Activity */}
        <Panel title={t("dash.panel.queryActivity")} subtitle={t("dash.panel.queryActivitySub")} action={{ label: t("nav.analytics"), onClick: () => router.push("/analytics") }} className="xl:col-span-2">
          <div className="flex h-44 items-end gap-2 px-1">
            {volume.map((d) => (
              <div key={d.date} className="group flex h-full flex-1 flex-col items-center gap-1.5">
                <div className="relative flex w-full flex-1 items-end">
                  <div className="absolute -top-6 left-1/2 hidden -translate-x-1/2 rounded bg-foreground px-1.5 py-0.5 text-2xs text-background group-hover:block">{d.count}</div>
                  <div
                    className="w-full rounded-t-md bg-primary/70 transition-colors group-hover:bg-primary"
                    style={{ height: `${Math.max(3, (d.count / maxVolume) * 100)}%` }}
                  />
                </div>
                <span className="text-2xs text-muted-foreground">{d.label}</span>
              </div>
            ))}
          </div>
          {analytics?.top_queries && analytics.top_queries.length > 0 && (
            <div className="mt-5 border-t border-border pt-4">
              <p className="mb-2 text-2xs font-semibold uppercase tracking-wide text-muted-foreground">{t("dash.mostAsked")}</p>
              <ul className="space-y-1.5">
                {analytics.top_queries.slice(0, 4).map((q) => (
                  <li key={q.query}>
                    <button onClick={() => router.push(`/query?q=${encodeURIComponent(q.query)}`)} className="flex w-full items-center justify-between gap-3 rounded-md px-2 py-1.5 text-left hover:bg-secondary">
                      <span className="truncate text-2sm text-foreground">{q.query}</span>
                      <span className="shrink-0 rounded-md bg-muted px-1.5 py-0.5 text-2xs text-muted-foreground">{q.count}×</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Panel>

        {/* Recent conversations */}
        <Panel title={t("dash.panel.recentConvos")} subtitle={t("dash.panel.recentConvosSub")} action={{ label: t("dash.allChats"), onClick: () => router.push("/query") }}>
          {loading ? (
            <Skeleton rows={4} />
          ) : conversations.length === 0 ? (
            <Empty text={t("dash.noConvos")} />
          ) : (
            <ul className="-mx-2 space-y-0.5">
              {conversations.map((c) => (
                <li key={c.id}>
                  <button onClick={() => router.push(`/query?c=${c.id}`)} className="flex w-full items-start gap-3 rounded-lg px-2 py-2 text-left hover:bg-secondary">
                    <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-xs font-bold text-primary">N</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-2sm font-medium text-foreground">{c.title}</span>
                      <span className="block text-2xs text-muted-foreground">
                        {t("dash.questions", { n: Math.ceil(c.message_count / 2) })} · {timeAgo(c.updated_at, t)}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {/* Sources */}
      <Panel title={t("dash.panel.dataSources")} subtitle={t("dash.panel.dataSourcesSub")} action={{ label: t("dash.manageSources"), onClick: () => router.push("/sources") }} flush>
        {loading ? (
          <div className="p-5"><Skeleton rows={3} /></div>
        ) : sources.length === 0 ? (
          <div className="p-5"><Empty text={t("dash.emptySources")} action={{ label: t("dash.addASource"), onClick: () => router.push("/sources") }} /></div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border text-left text-2xs font-semibold uppercase tracking-wide text-muted-foreground">
                  <th className="px-5 py-2.5">{t("dash.col.source")}</th>
                  <th className="px-5 py-2.5">{t("dash.col.type")}</th>
                  <th className="px-5 py-2.5">{t("dash.col.status")}</th>
                  <th className="px-5 py-2.5 text-right">{t("dash.col.documents")}</th>
                  <th className="px-5 py-2.5">{t("dash.col.lastSync")}</th>
                  <th className="px-5 py-2.5 text-right">{t("dash.col.coverage")}</th>
                  <th className="px-5 py-2.5"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {sources.map((s) => {
                  const pct = totals.documents ? (s.documentCount / totals.documents) * 100 : 0;
                  const busy = syncing.has(s.id) || s.status === "warning";
                  return (
                    <tr key={s.id} className="hover:bg-muted/40">
                      <td className="px-5 py-3">
                        <p className="text-2sm font-medium text-foreground">{s.name}</p>
                        {s.lastError && s.status === "error" && <p className="max-w-xs truncate text-2xs text-destructive" title={s.lastError}>{s.lastError}</p>}
                      </td>
                      <td className="px-5 py-3">
                        {(() => { const m = sourceTypeMeta(s.type); return <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-2xs font-medium ${m.tint}`}>{m.icon("h-3.5 w-3.5")}{m.label}</span>; })()}
                      </td>
                      <td className="px-5 py-3">
                        <span className="inline-flex items-center gap-1.5 text-2sm text-foreground">
                          <span className={`h-2 w-2 rounded-full ${s.status === "healthy" ? "bg-success" : s.status === "warning" ? "animate-pulse bg-warning" : "bg-destructive"}`} />
                          {s.status === "healthy" ? t("dash.status.active") : s.status === "warning" ? t("dash.status.syncing") : t("dash.status.error")}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-right text-2sm tabular-nums text-foreground">{s.documentCount.toLocaleString()}</td>
                      <td className="px-5 py-3 text-2sm text-muted-foreground">{s.lastSync}</td>
                      <td className="px-5 py-3">
                        <div className="ml-auto flex w-28 items-center gap-2">
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"><div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} /></div>
                          <span className="w-8 text-right text-2xs tabular-nums text-muted-foreground">{pct.toFixed(0)}%</span>
                        </div>
                      </td>
                      <td className="px-5 py-3 text-right">
                        {me?.role !== "viewer" && <button onClick={() => handleSync(s.id)} disabled={busy} className="rounded-md border border-border px-2.5 py-1 text-2xs font-medium text-foreground hover:bg-secondary disabled:opacity-50">
                          {busy ? t("dash.syncingBtn") : t("dash.syncNow")}
                        </button>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Pieces
// ---------------------------------------------------------------------------

function QuickAction({ label, onClick, icon }: { label: string; onClick: () => void; icon: string }) {
  return (
    <button onClick={onClick} className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-2 text-2sm font-medium text-foreground hover:border-primary/40">
      <svg className="h-4 w-4 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}><path strokeLinecap="round" strokeLinejoin="round" d={icon} /></svg>
      {label}
    </button>
  );
}

function Stat({ label, value, sub, tone, children }: { label: string; value: string | number; sub?: string; tone?: "success" | "danger"; children?: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-xl border border-border bg-card p-5">
      <div className="min-w-0">
        <p className="text-2sm font-medium text-muted-foreground">{label}</p>
        <p className="mt-1.5 text-2xl font-semibold tracking-tight text-card-foreground">{typeof value === "number" ? value.toLocaleString() : value}</p>
        {sub && <p className={`mt-1 truncate text-2xs ${tone === "danger" ? "text-destructive" : tone === "success" ? "text-success" : "text-muted-foreground"}`}>{sub}</p>}
      </div>
      {children}
    </div>
  );
}

function Sparkline({ data }: { data: number[] }) {
  const max = Math.max(1, ...data);
  const w = 72, h = 32;
  const pts = data.map((v, i) => `${(i / (data.length - 1)) * w},${h - (v / max) * (h - 2) - 1}`).join(" ");
  return (
    <svg width={w} height={h} className="shrink-0 text-primary" viewBox={`0 0 ${w} ${h}`}>
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

function Panel({ title, subtitle, action, children, className = "", flush = false }: { title: string; subtitle?: string; action?: { label: string; onClick: () => void }; children: React.ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={`rounded-xl border border-border bg-card ${className}`}>
      <div className="flex items-center justify-between border-b border-border px-5 py-3.5">
        <div>
          <h2 className="text-sm font-semibold text-card-foreground">{title}</h2>
          {subtitle && <p className="text-2xs text-muted-foreground">{subtitle}</p>}
        </div>
        {action && <button onClick={action.onClick} className="text-2sm font-medium text-primary hover:underline">{action.label}</button>}
      </div>
      <div className={flush ? "" : "p-5"}>{children}</div>
    </section>
  );
}

function Skeleton({ rows }: { rows: number }) {
  return <div className="space-y-2">{Array.from({ length: rows }).map((_, i) => <div key={i} className="h-9 animate-pulse rounded-lg bg-secondary" />)}</div>;
}

function Empty({ text, action }: { text: string; action?: { label: string; onClick: () => void } }) {
  return (
    <div className="py-6 text-center">
      <p className="text-2sm text-muted-foreground">{text}</p>
      {action && <button onClick={action.onClick} className="mt-3 rounded-lg bg-primary px-3 py-1.5 text-2sm font-medium text-primary-foreground hover:opacity-90">{action.label}</button>}
    </div>
  );
}
