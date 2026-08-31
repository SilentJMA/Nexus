"use client";

import { useRouter } from "next/navigation";
import StatsCard from "@/components/StatsCard";

const MOCK_RECENT_QUERIES = [
  { query: "How does the checkpoint restore work?", project: "Platform", time: "2 min ago" },
  { query: "NFS mount configuration for large clusters", project: "Infra", time: "15 min ago" },
  { query: "Who knows about the compiler pipeline?", project: "Compiler", time: "1 hr ago" },
  { query: "Slack bot deployment runbook", project: "Platform", time: "3 hrs ago" },
];

const MOCK_SOURCE_HEALTH = [
  { name: "#platform-eng", type: "slack", status: "ok", lastSync: "2 min ago" },
  { name: "monolith", type: "code", status: "ok", lastSync: "5 min ago" },
  { name: "Engineering Wiki", type: "wiki", status: "ok", lastSync: "1 hr ago" },
  { name: "#incidents", type: "slack", status: "error", lastSync: "3 hrs ago" },
];

export default function Dashboard() {
  const router = useRouter();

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
          value={24}
          change="+3 this week"
          changeType="positive"
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="M20.25 6.375c0 2.278-3.694 4.125-8.25 4.125S3.75 8.653 3.75 6.375m16.5 0c0-2.278-3.694-4.125-8.25-4.125S3.75 4.097 3.75 6.375m16.5 0v11.25c0 2.278-3.694 4.125-8.25 4.125s-8.25-1.847-8.25-4.125V6.375" /></svg>}
        />
        <StatsCard
          title="Embeddings"
          value="142.3K"
          change="+12.4K this month"
          changeType="positive"
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="M3.75 3v11.25A2.25 2.25 0 0 0 6 16.5h2.25M3.75 3h-1.5m1.5 0h16.5m0 0h1.5m-1.5 0v11.25A2.25 2.25 0 0 1 18 16.5h-2.25m-7.5 0h7.5m-7.5 0-1 3m8.5-3 1 3m0 0 .5 1.5m-.5-1.5h-9.5m0 0-.5 1.5" /></svg>}
        />
        <StatsCard
          title="Queries Today"
          value={847}
          change="+12% vs yesterday"
          changeType="positive"
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" /></svg>}
        />
        <StatsCard
          title="Active Projects"
          value={8}
          change="2 pending approval"
          changeType="neutral"
          icon={<svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}><path strokeLinecap="round" strokeLinejoin="round" d="M2.25 12.75V12A2.25 2.25 0 0 1 4.5 9.75h15A2.25 2.25 0 0 1 21.75 12v.75m-8.69-6.44-2.12-2.12a1.5 1.5 0 0 0-1.061-.44H4.5A2.25 2.25 0 0 0 2.25 6v12a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9a2.25 2.25 0 0 0-2.25-2.25h-5.379a1.5 1.5 0 0 1-1.06-.44Z" /></svg>}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Recent queries */}
        <div className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-5 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">Recent Queries</h2>
          </div>
          <div className="divide-y divide-border">
            {MOCK_RECENT_QUERIES.map((q, i) => (
              <div key={i} className="flex items-center justify-between px-5 py-3.5">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-2sm font-medium text-card-foreground">{q.query}</p>
                  <p className="mt-0.5 text-2xs text-muted-foreground">{q.project}</p>
                </div>
                <span className="ms-4 shrink-0 text-2xs text-muted-foreground">{q.time}</span>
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
            {MOCK_SOURCE_HEALTH.map((s, i) => (
              <div key={i} className="flex items-center justify-between px-5 py-3.5">
                <div className="flex items-center gap-3">
                  <span
                    className={`inline-flex h-2.5 w-2.5 rounded-full ${
                      s.status === "ok" ? "bg-success" : "bg-destructive"
                    }`}
                  />
                  <div>
                    <p className="text-2sm font-medium text-card-foreground">{s.name}</p>
                    <p className="text-2xs text-muted-foreground">{s.type}</p>
                  </div>
                </div>
                <span className="text-2xs text-muted-foreground">{s.lastSync}</span>
              </div>
            ))}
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
