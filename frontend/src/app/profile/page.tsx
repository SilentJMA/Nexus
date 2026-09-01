"use client";

import { Suspense, useState, useEffect, useCallback } from "react";
import { useSearchParams } from "next/navigation";
import {
  fetchApiKeys,
  createApiKey,
  revokeApiKey,
  fetchAuditLog,
  type ApiKeyInfo,
  type ApiKeyCreateResult,
  type AuditLogEntry,
} from "@/lib/api";

const MOCK_API_KEYS = [
  { id: "1", name: "CLI Access", key_prefix: "dk_cli_...", created_at: "2024-08-15T00:00:00Z", last_used_at: "2024-08-30T10:00:00Z" },
  { id: "2", name: "CI Pipeline", key_prefix: "dk_ci_...", created_at: "2024-07-22T00:00:00Z", last_used_at: "2024-08-31T09:00:00Z" },
  { id: "3", name: "MCP Server", key_prefix: "dk_mcp_...", created_at: "2024-09-01T00:00:00Z", last_used_at: "2024-08-29T00:00:00Z" },
];

const MOCK_ACTIVITY: AuditLogEntry[] = [
  { id: "1", action: "query", resource: "How does checkpoint restore work?", details: {}, created_at: new Date(Date.now() - 120000).toISOString() },
  { id: "2", action: "create_source", resource: "engineering-general (Slack)", details: {}, created_at: new Date(Date.now() - 3600000).toISOString() },
  { id: "3", action: "create_project", resource: "Customer Support", details: {}, created_at: new Date(Date.now() - 10800000).toISOString() },
  { id: "4", action: "query", resource: "NFS mount configuration for large clusters", details: {}, created_at: new Date(Date.now() - 18000000).toISOString() },
  { id: "5", action: "update_settings", resource: "Changed rerank model to gpt-4o-mini", details: {}, created_at: new Date(Date.now() - 86400000).toISOString() },
];

function formatTimeAgo(isoDate: string): string {
  const diff = Date.now() - new Date(isoDate).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} hr ago`;
  const days = Math.floor(hours / 24);
  return `${days} day${days > 1 ? "s" : ""} ago`;
}

function actionLabel(action: string): string {
  const labels: Record<string, string> = {
    query: "Queried",
    create_source: "Added source",
    create_project: "Created project",
    update_settings: "Updated settings",
    create_key: "Created API key",
    revoke_key: "Revoked API key",
    delete_source: "Deleted source",
    delete_project: "Deleted project",
  };
  return labels[action] || action;
}

function actionColor(action: string): string {
  if (action === "query") return "bg-info/10 text-info";
  if (action.startsWith("create")) return "bg-success/10 text-success";
  if (action.startsWith("delete") || action.startsWith("revoke")) return "bg-destructive/10 text-destructive";
  return "bg-warning/10 text-warning";
}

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

  // API Keys state
  const [apiKeys, setApiKeys] = useState<ApiKeyInfo[]>([]);
  const [keysLoading, setKeysLoading] = useState(false);
  const [newKeyName, setNewKeyName] = useState("");
  const [showCreateKey, setShowCreateKey] = useState(false);
  const [createdKey, setCreatedKey] = useState<string | null>(null);

  // Activity state
  const [activity, setActivity] = useState<AuditLogEntry[]>([]);
  const [activityLoading, setActivityLoading] = useState(false);

  useEffect(() => {
    setActiveTab(paramTab);
  }, [paramTab]);

  const loadApiKeys = useCallback(async () => {
    setKeysLoading(true);
    const keys = await fetchApiKeys();
    setApiKeys(keys.length > 0 ? keys : MOCK_API_KEYS);
    setKeysLoading(false);
  }, []);

  const loadActivity = useCallback(async () => {
    setActivityLoading(true);
    const entries = await fetchAuditLog();
    setActivity(entries.length > 0 ? entries : MOCK_ACTIVITY);
    setActivityLoading(false);
  }, []);

  useEffect(() => {
    if (activeTab === "api-keys") loadApiKeys();
    if (activeTab === "activity") loadActivity();
  }, [activeTab, loadApiKeys, loadActivity]);

  const handleSave = () => {
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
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
      alert("Failed to create API key");
    }
  };

  const handleRevokeKey = async (id: string) => {
    try {
      await revokeApiKey(id);
      await loadApiKeys();
    } catch {
      alert("Failed to revoke API key");
    }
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
          {createdKey && (
            <div className="rounded-lg border border-success/30 bg-success/10 px-4 py-3">
              <p className="text-2sm font-medium text-success">API key created! Copy it now — it won't be shown again.</p>
              <code className="mt-1 block rounded bg-secondary px-3 py-2 text-2sm text-secondary-foreground">{createdKey}</code>
              <button onClick={() => setCreatedKey(null)} className="mt-2 text-2xs text-muted-foreground hover:underline">Dismiss</button>
            </div>
          )}

          <div className="rounded-xl border border-border bg-card">
            <div className="flex items-center justify-between border-b border-border px-6 py-4">
              <div>
                <h2 className="text-sm font-semibold text-card-foreground">API Keys</h2>
                <p className="mt-0.5 text-2xs text-muted-foreground">Manage keys for programmatic access</p>
              </div>
              <button
                onClick={() => setShowCreateKey(true)}
                className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90"
              >
                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                </svg>
                Create Key
              </button>
            </div>

            {showCreateKey && (
              <div className="border-b border-border px-6 py-4">
                <div className="flex items-end gap-3">
                  <div className="flex-1">
                    <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Key Name</label>
                    <input
                      type="text"
                      value={newKeyName}
                      onChange={(e) => setNewKeyName(e.target.value)}
                      placeholder="e.g., CI Pipeline"
                      className="form-input"
                      autoFocus
                    />
                  </div>
                  <button onClick={handleCreateKey} disabled={!newKeyName.trim()} className="rounded-lg bg-primary px-4 py-2.5 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50">Create</button>
                  <button onClick={() => { setShowCreateKey(false); setNewKeyName(""); }} className="rounded-lg border border-border px-4 py-2.5 text-2sm font-medium text-foreground hover:bg-secondary">Cancel</button>
                </div>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-border">
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">Name</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">Key</th>
                    <th className="px-6 py-3 text-start text-2xs font-medium uppercase tracking-wider text-muted-foreground">Last Used</th>
                    <th className="px-6 py-3 text-end text-2xs font-medium uppercase tracking-wider text-muted-foreground">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {keysLoading ? (
                    <tr><td colSpan={4} className="px-6 py-8 text-center text-2sm text-muted-foreground">Loading...</td></tr>
                  ) : apiKeys.map((key) => (
                    <tr key={key.id}>
                      <td className="px-6 py-3.5">
                        <p className="text-2sm font-medium text-card-foreground">{key.name}</p>
                        <p className="text-2xs text-muted-foreground">Created {formatTimeAgo(key.created_at)}</p>
                      </td>
                      <td className="px-6 py-3.5">
                        <code className="rounded bg-secondary px-2 py-1 text-2xs text-secondary-foreground">{key.key_prefix}</code>
                      </td>
                      <td className="px-6 py-3.5 text-2sm text-muted-foreground">
                        {key.last_used_at ? formatTimeAgo(key.last_used_at) : "Never"}
                      </td>
                      <td className="px-6 py-3.5 text-end">
                        <button onClick={() => handleRevokeKey(key.id)} className="text-2sm font-medium text-destructive hover:underline">Revoke</button>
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
            {activityLoading ? (
              <div className="px-6 py-8 text-center text-2sm text-muted-foreground">Loading...</div>
            ) : activity.map((item) => (
              <div key={item.id} className="flex items-center gap-4 px-6 py-4">
                <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${actionColor(item.action)}`}>
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                    {item.action === "query" ? (
                      <path strokeLinecap="round" strokeLinejoin="round" d="m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" />
                    ) : item.action.startsWith("create") ? (
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                    ) : item.action.startsWith("delete") || item.action.startsWith("revoke") ? (
                      <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                    ) : (
                      <path strokeLinecap="round" strokeLinejoin="round" d="M9.594 3.94c.09-.542.56-.94 1.11-.94h2.593c.55 0 1.02.398 1.11.94l.213 1.281c.063.374.313.686.645.87.074.04.147.083.22.127.325.196.72.257 1.075.124l1.217-.456a1.125 1.125 0 0 1 1.37.49l1.296 2.247a1.125 1.125 0 0 1-.26 1.431l-1.003.827c-.293.241-.438.613-.43.992a7.723 7.723 0 0 1 0 .255c-.008.378.137.75.43.991l1.004.827c.424.35.534.954.26 1.43l-1.298 2.247a1.125 1.125 0 0 1-1.369.491l-1.217-.456c-.355-.133-.75-.072-1.076.124a6.47 6.47 0 0 1-.22.128c-.331.183-.581.495-.644.869l-.213 1.281c-.09.543-.56.94-1.11.94h-2.594c-.55 0-1.019-.398-1.11-.94l-.213-1.281c-.062-.374-.312-.686-.644-.87a6.52 6.52 0 0 1-.22-.127c-.325-.196-.72-.257-1.076-.124l-1.217.456a1.125 1.125 0 0 1-1.369-.49l-1.297-2.247a1.125 1.125 0 0 1 .26-1.431l1.004-.827c.292-.24.437-.613.43-.991a6.932 6.932 0 0 1 0-.255c.007-.38-.138-.751-.43-.992l-1.004-.827a1.125 1.125 0 0 1-.26-1.43l1.297-2.247a1.125 1.125 0 0 1 1.37-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.22-.128.332-.183.582-.495.644-.869l.214-1.28Z" />
                    )}
                  </svg>
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-2sm text-card-foreground">
                    <span className="font-medium">{actionLabel(item.action)}</span>{" "}
                    <span className="text-muted-foreground">{item.resource}</span>
                  </p>
                </div>
                <span className="shrink-0 text-2xs text-muted-foreground">{formatTimeAgo(item.created_at)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
