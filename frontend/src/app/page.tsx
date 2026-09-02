"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import StatsCard from "@/components/StatsCard";
import OnboardingWizard from "@/components/OnboardingWizard";
import {
  fetchDashboardStats,
  fetchSources,
  fetchProjects,
  fetchRecentQueries,
  type DashboardStats,
  type Source,
  type RecentQuery,
} from "@/lib/api";

export default function Dashboard() {
  const router = useRouter();
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [recentQueries, setRecentQueries] = useState<RecentQuery[]>([]);
  const [loading, setLoading] = useState(true);
  const [showOnboarding, setShowOnboarding] = useState(false);

  useEffect(() => {
    loadDashboard();
  }, []);

  function loadDashboard() {
    setLoading(true);
    Promise.all([fetchDashboardStats(), fetchSources(), fetchProjects(), fetchRecentQueries()])
      .then(([statsData, sourcesData, projects, queriesData]) => {
        setStats(statsData);
        setSources(sourcesData);
        setRecentQueries(queriesData);
        let onboardingDone = false;
        try { onboardingDone = localStorage.getItem("nexus-onboarding-complete") === "true"; } catch {}
        if (projects.length === 0 && sourcesData.length === 0 && !onboardingDone) {
          setShowOnboarding(true);
        }
      })
      .finally(() => setLoading(false));
  }

  const healthSources = sources.slice(0, 4);

  if (showOnboarding) {
    return <OnboardingWizard onComplete={() => { setShowOnboarding(false); loadDashboard(); }} />;
  }

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-foreground">Dashboard</h1>
        <p className="mt-1 text-2sm text-muted-foreground">Overview of your knowledge base</p>
      </div>

      {/* Stats cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatsCard
          title="Total Sources"
          value={loading ? "—" : (stats?.totalSources ?? 0)}
          change={loading ? "" : `${sources.filter((s) => s.status === "healthy").length} healthy`}
          changeType="positive"
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="M20.25 6.375c0 2.278-3.694 4.125-8.25 4.125S3.75 8.653 3.75 6.375m16.5 0c0-2.278-3.694-4.125-8.25-4.125S3.75 4.097 3.75 6.375m16.5 0v11.25c0 2.278-3.694 4.125-8.25 4.125s-8.25-1.847-8.25-4.125V6.375" /></svg>}
        />
        <StatsCard
          title="Documents"
          value={loading ? "—" : sources.reduce((sum, s) => sum + s.documentCount, 0).toLocaleString()}
          change={loading ? "" : `Across ${stats?.totalSources ?? 0} sources`}
          changeType="neutral"
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m0 12.75h7.5m-7.5 3H12M10.5 2.25H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z" /></svg>}
        />
        <StatsCard
          title="Projects"
          value={loading ? "—" : (stats?.totalProjects ?? 0)}
          change=""
          changeType="neutral"
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="M2.25 12.75V12A2.25 2.25 0 0 1 4.5 9.75h15A2.25 2.25 0 0 1 21.75 12v.75m-8.69-6.44-2.12-2.12a1.5 1.5 0 0 0-1.061-.44H4.5A2.25 2.25 0 0 0 2.25 6v12a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9a2.25 2.25 0 0 0-2.25-2.25h-5.379a1.5 1.5 0 0 1-1.06-.44Z" /></svg>}
        />
        <StatsCard
          title="Source Errors"
          value={loading ? "—" : sources.filter((s) => s.status === "error").length}
          change={loading ? "" : sources.filter((s) => s.status === "error").length > 0 ? "Needs attention" : "All clear"}
          changeType={sources.filter((s) => s.status === "error").length > 0 ? "negative" : "positive"}
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126ZM12 15.75h.007v.008H12v-.008Z" /></svg>}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Recent queries */}
        <div className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-5 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">Recent Queries</h2>
          </div>
          <div className="divide-y divide-border">
            {recentQueries.length === 0 ? (
              <div className="px-5 py-8 text-center text-2sm text-muted-foreground">No queries yet. Ask your first question!</div>
            ) : recentQueries.map((q) => (
              <div key={q.id} className="flex items-center justify-between px-5 py-3.5">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-2sm font-medium text-card-foreground">{q.query}</p>
                  <p className="mt-0.5 text-2xs text-muted-foreground">{q.projectName}</p>
                </div>
                <span className="ms-4 shrink-0 text-2xs text-muted-foreground">{q.timestamp}</span>
              </div>
            ))}
          </div>
          <div className="border-t border-border px-5 py-3">
            <button
              onClick={() => router.push("/query")}
              className="text-2sm font-medium text-primary hover:underline"
            >
              Ask a question
            </button>
          </div>
        </div>

        {/* Source health */}
        <div className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-5 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">Source Health</h2>
          </div>
          <div className="divide-y divide-border">
            {loading ? (
              <div className="px-5 py-8 text-center text-2sm text-muted-foreground">Loading...</div>
            ) : healthSources.length === 0 ? (
              <div className="px-5 py-8 text-center text-2sm text-muted-foreground">No sources configured</div>
            ) : (
              healthSources.map((s) => (
                <div key={s.id} className="flex items-center justify-between px-5 py-3.5">
                  <div className="flex items-center gap-3">
                    <span
                      className={`inline-flex h-2.5 w-2.5 rounded-full ${
                        s.status === "healthy" ? "bg-success" : s.status === "warning" ? "bg-warning" : "bg-destructive"
                      }`}
                    />
                    <div>
                      <p className="text-2sm font-medium text-card-foreground">{s.name}</p>
                      <p className="text-2xs text-muted-foreground">{s.type}</p>
                    </div>
                  </div>
                  <span className="text-2xs text-muted-foreground">{s.lastSync}</span>
                </div>
              ))
            )}
          </div>
          <div className="border-t border-border px-5 py-3">
            <button
              onClick={() => router.push("/sources")}
              className="text-2sm font-medium text-primary hover:underline"
            >
              View all sources
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
