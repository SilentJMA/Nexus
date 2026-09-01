"use client";

import { Suspense, useState, useEffect } from "react";
import { useSearchParams } from "next/navigation";

const MOCK_API_KEYS = [
  { id: "1", name: "CLI Access", prefix: "dk_cli_", created: "2024-08-15", lastUsed: "2 hours ago", project: "All Projects" },
  { id: "2", name: "CI Pipeline", prefix: "dk_ci_", created: "2024-07-22", lastUsed: "5 min ago", project: "Backend API" },
  { id: "3", name: "MCP Server", prefix: "dk_mcp_", created: "2024-09-01", lastUsed: "1 day ago", project: "Engineering Wiki" },
];

const MOCK_ACTIVITY = [
  { action: "Queried", target: "How does checkpoint restore work?", project: "Platform", time: "2 min ago" },
  { action: "Added source", target: "engineering-general (Slack)", project: "Backend API", time: "1 hour ago" },
  { action: "Created project", target: "Customer Support", project: "—", time: "3 hours ago" },
  { action: "Queried", target: "NFS mount configuration for large clusters", project: "Infra", time: "5 hours ago" },
  { action: "Updated settings", target: "Changed rerank model to gpt-4o-mini", project: "—", time: "1 day ago" },
];

export default function ProfilePage() {
  return (
    <Suspense>
      <ProfileContent />
    </Suspense>
  );
}

function ProfileContent() {
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab");
  const validTabs = ["profile", "api-keys", "activity"] as const;
  type Tab = typeof validTabs[number];
  const paramTab = validTabs.includes(tabParam as Tab) ? (tabParam as Tab) : "profile";
  const [activeTab, setActiveTab] = useState<Tab>(paramTab);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setActiveTab(paramTab);
  }, [paramTab]);

  const handleSave = () => {
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  const tabs = [
    { id: "profile" as const, label: "Profile" },
    { id: "api-keys" as const, label: "API Keys" },
    { id: "activity" as const, label: "Activity" },
  ];

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      {/* Profile header */}
      <div className="flex items-center gap-5 rounded-xl border border-border bg-card p-6">
        <div className="flex h-20 w-20 shrink-0 items-center justify-center rounded-full bg-primary text-2xl font-bold text-primary-foreground">
          AU
        </div>
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold tracking-tight text-card-foreground">Admin User</h1>
          <p className="text-2sm text-muted-foreground">admin@nexuskb.io</p>
          <div className="mt-2 flex items-center gap-3">
            <span className="inline-flex items-center rounded-md bg-primary/10 px-2.5 py-1 text-2xs font-medium text-primary">
              Admin
            </span>
            <span className="text-2xs text-muted-foreground">Member since Aug 2024</span>
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 rounded-lg border border-border bg-card p-1">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`rounded-md px-4 py-2 text-2sm font-medium transition-colors ${
              activeTab === tab.id
                ? "bg-primary text-primary-foreground"
                : "text-muted-foreground hover:bg-secondary hover:text-foreground"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Profile tab */}
      {activeTab === "profile" && (
        <div className="space-y-6">
          <div className="rounded-xl border border-border bg-card">
            <div className="border-b border-border px-6 py-4">
              <h2 className="text-sm font-semibold text-card-foreground">Personal Information</h2>
              <p className="mt-0.5 text-2xs text-muted-foreground">Update your name and contact details</p>
            </div>
            <div className="space-y-5 px-6 py-5">
              <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center">
                <label className="text-2sm font-medium text-card-foreground">Full Name</label>
                <input type="text" defaultValue="Admin User" className="form-input" />
              </div>
              <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center">
                <label className="text-2sm font-medium text-card-foreground">Email</label>
                <input type="email" defaultValue="admin@nexuskb.io" className="form-input" />
              </div>
              <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center">
                <label className="text-2sm font-medium text-card-foreground">Role</label>
                <div className="flex h-10 items-center">
                  <span className="inline-flex items-center rounded-md bg-primary/10 px-2.5 py-1 text-2xs font-medium text-primary">
                    Admin
                  </span>
                </div>
              </div>
              <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center">
                <label className="text-2sm font-medium text-card-foreground">Timezone</label>
                <select defaultValue="America/Los_Angeles" className="form-input">
                  <option value="America/New_York">Eastern (UTC-5)</option>
                  <option value="America/Chicago">Central (UTC-6)</option>
                  <option value="America/Denver">Mountain (UTC-7)</option>
                  <option value="America/Los_Angeles">Pacific (UTC-8)</option>
                  <option value="Europe/London">London (UTC+0)</option>
                  <option value="Europe/Berlin">Berlin (UTC+1)</option>
                  <option value="Asia/Tokyo">Tokyo (UTC+9)</option>
                </select>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-border bg-card">
            <div className="border-b border-border px-6 py-4">
              <h2 className="text-sm font-semibold text-card-foreground">Preferences</h2>
              <p className="mt-0.5 text-2xs text-muted-foreground">Customize your experience</p>
            </div>
            <div className="space-y-5 px-6 py-5">
              <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center">
                <label className="text-2sm font-medium text-card-foreground">Default Project</label>
                <select defaultValue="proj-1" className="form-input">
                  <option value="proj-1">Backend API</option>
                  <option value="proj-2">HR Docs</option>
                  <option value="proj-3">DevOps</option>
                  <option value="proj-4">Engineering Wiki</option>
                </select>
              </div>
              <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center">
                <label className="text-2sm font-medium text-card-foreground">Results Per Query</label>
                <select defaultValue="10" className="form-input">
                  <option value="5">5</option>
                  <option value="10">10</option>
                  <option value="20">20</option>
                  <option value="50">50</option>
                </select>
              </div>
            </div>
          </div>

          <div className="flex justify-end">
            <button
              onClick={handleSave}
              className={`inline-flex items-center gap-2 rounded-lg px-6 py-2.5 text-2sm font-medium text-primary-foreground shadow-lg transition-all ${
                saved ? "bg-success" : "bg-primary hover:opacity-90"
              }`}
            >
              {saved ? (
                <>
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" />
                  </svg>
                  Saved
                </>
              ) : (
                "Save Changes"
              )}
            </button>
          </div>
        </div>
      )}

      {/* API Keys tab */}
      {activeTab === "api-keys" && (
        <div className="space-y-6">
          <div className="rounded-xl border border-border bg-card">
            <div className="flex items-center justify-between border-b border-border px-6 py-4">
              <div>
                <h2 className="text-sm font-semibold text-card-foreground">API Keys</h2>
                <p className="mt-0.5 text-2xs text-muted-foreground">Manage keys for programmatic access</p>
              </div>
              <button className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90">
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                </svg>
                Create Key
              </button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border">
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">Name</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">Key</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">Project</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">Last Used</th>
                    <th className="px-6 py-3 text-end text-2xs font-medium uppercase tracking-wider text-muted-foreground">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {MOCK_API_KEYS.map((key) => (
                    <tr key={key.id}>
                      <td className="px-6 py-3.5">
                        <p className="text-2sm font-medium text-card-foreground">{key.name}</p>
                        <p className="text-2xs text-muted-foreground">Created {key.created}</p>
                      </td>
                      <td className="px-6 py-3.5">
                        <code className="rounded bg-secondary px-2 py-1 text-2xs text-secondary-foreground">{key.prefix}••••••••</code>
                      </td>
                      <td className="px-6 py-3.5 text-2sm text-muted-foreground">{key.project}</td>
                      <td className="px-6 py-3.5 text-2sm text-muted-foreground">{key.lastUsed}</td>
                      <td className="px-6 py-3.5 text-end">
                        <button className="text-2sm font-medium text-destructive hover:underline">Revoke</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Activity tab */}
      {activeTab === "activity" && (
        <div className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-6 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">Recent Activity</h2>
            <p className="mt-0.5 text-2xs text-muted-foreground">Your recent actions across all projects</p>
          </div>
          <div className="divide-y divide-border">
            {MOCK_ACTIVITY.map((item, i) => (
              <div key={i} className="flex items-center gap-4 px-6 py-4">
                <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${
                  item.action === "Queried" ? "bg-info/10 text-info" :
                  item.action === "Added source" ? "bg-success/10 text-success" :
                  item.action === "Created project" ? "bg-primary/10 text-primary" :
                  "bg-warning/10 text-warning"
                }`}>
                  {item.action === "Queried" && (
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
                    </svg>
                  )}
                  {item.action === "Added source" && (
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                    </svg>
                  )}
                  {item.action === "Created project" && (
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M2.25 12.75V12A2.25 2.25 0 0 1 4.5 9.75h15A2.25 2.25 0 0 1 21.75 12v.75" />
                    </svg>
                  )}
                  {item.action === "Updated settings" && (
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M9.594 3.94c.09-.542.56-.94 1.11-.94h2.593c.55 0 1.02.398 1.11.94l.213 1.281c.063.374.313.686.645.87.074.04.147.083.22.127.325.196.72.257 1.075.124l1.217-.456a1.125 1.125 0 0 1 1.37.49l1.296 2.247a1.125 1.125 0 0 1-.26 1.431l-1.003.827c-.293.241-.438.613-.43.992a7.723 7.723 0 0 1 0 .255c-.008.378.137.75.43.991l1.004.827c.424.35.534.954.26 1.43l-1.298 2.247a1.125 1.125 0 0 1-1.369.491l-1.217-.456c-.355-.133-.75-.072-1.076.124a6.47 6.47 0 0 1-.22.128c-.331.183-.581.495-.644.869l-.213 1.281c-.09.543-.56.94-1.11.94h-2.594c-.55 0-1.019-.398-1.11-.94l-.213-1.281c-.062-.374-.312-.686-.644-.87a6.52 6.52 0 0 1-.22-.127c-.325-.196-.72-.257-1.076-.124l-1.217.456a1.125 1.125 0 0 1-1.369-.49l-1.297-2.247a1.125 1.125 0 0 1 .26-1.431l1.004-.827c.292-.24.437-.613.43-.991a6.932 6.932 0 0 1 0-.255c.007-.38-.138-.751-.43-.992l-1.004-.827a1.125 1.125 0 0 1-.26-1.43l1.297-2.247a1.125 1.125 0 0 1 1.37-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.22-.128.332-.183.582-.495.644-.869l.214-1.28Z" />
                    </svg>
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-2sm text-card-foreground">
                    <span className="font-medium">{item.action}</span>{" "}
                    <span className="text-muted-foreground">{item.target}</span>
                  </p>
                  {item.project !== "—" && (
                    <p className="text-2xs text-muted-foreground">{item.project}</p>
                  )}
                </div>
                <span className="shrink-0 text-2xs text-muted-foreground">{item.time}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
