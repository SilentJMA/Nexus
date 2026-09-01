"use client";

import { useState, useEffect } from "react";
import { fetchSettings, type AppSettings } from "@/lib/api";

const PROVIDER_OPTIONS = ["anthropic", "openai", "ollama"];

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<"general" | "providers" | "search" | "auth" | "notifications">("general");
  const [saved, setSaved] = useState(false);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchSettings()
      .then((data) => setSettings(data))
      .finally(() => setLoading(false));
  }, []);

  const handleSave = () => {
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  const g = settings?.general || {};
  const p = settings?.llm_providers || {};
  const s = settings?.search || {};
  const a = settings?.auth || {};
  const n = settings?.notifications || {};

  const tabs = [
    { id: "general" as const, label: "General" },
    { id: "providers" as const, label: "LLM Providers" },
    { id: "search" as const, label: "Search" },
    { id: "auth" as const, label: "Authentication" },
    { id: "notifications" as const, label: "Notifications" },
  ];

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-foreground">Settings</h1>
        <p className="mt-1 text-2sm text-muted-foreground">Configure your Nexus instance</p>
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

      {loading && (
        <div className="rounded-xl border border-border bg-card px-6 py-8 text-center text-2sm text-muted-foreground">Loading settings...</div>
      )}

      {/* General */}
      {activeTab === "general" && !loading && (
        <div className="space-y-6">
          <SettingsCard title="Instance Information" description="Basic configuration for your Nexus deployment">
            <FormField label="Instance Name">
              <input type="text" defaultValue={g.instance_name || "Nexus"} className="form-input" />
            </FormField>
            <FormField label="Instance URL">
              <input type="url" defaultValue={g.instance_url || "https://kb.example.com"} className="form-input" />
            </FormField>
            <FormField label="Default Project">
              <select defaultValue={g.default_project || "proj-1"} className="form-input">
                <option value="proj-1">Backend API</option>
                <option value="proj-2">HR Docs</option>
                <option value="proj-3">DevOps</option>
                <option value="proj-4">Engineering Wiki</option>
              </select>
            </FormField>
          </SettingsCard>

          <SettingsCard title="Data Retention" description="Control how long data is stored">
            <FormField label="Query Log Retention">
              <select defaultValue={String(g.query_log_retention_days || 90)} className="form-input">
                <option value="30">30 days</option>
                <option value="60">60 days</option>
                <option value="90">90 days</option>
                <option value="180">180 days</option>
                <option value="365">1 year</option>
              </select>
            </FormField>
            <FormField label="Audit Log Retention">
              <select defaultValue={String(g.audit_log_retention_days || 365)} className="form-input">
                <option value="90">90 days</option>
                <option value="180">180 days</option>
                <option value="365">1 year</option>
                <option value="730">2 years</option>
              </select>
            </FormField>
          </SettingsCard>
        </div>
      )}

      {/* LLM Providers */}
      {activeTab === "providers" && !loading && (
        <div className="space-y-6">
          <SettingsCard title="Provider Routing" description="Map each capability to a provider and model">
            <FormField label="Embedding Provider">
              <div className="grid gap-3 sm:grid-cols-2">
                <select defaultValue={p.embed_provider || "openai"} className="form-input">
                  {PROVIDER_OPTIONS.map((pv) => <option key={pv} value={pv}>{pv}</option>)}
                </select>
                <input type="text" defaultValue={p.embed_model || "text-embedding-3-large"} placeholder="Model name" className="form-input" />
              </div>
            </FormField>
            <FormField label="Distillation Provider">
              <div className="grid gap-3 sm:grid-cols-2">
                <select defaultValue={p.complete_provider || "anthropic"} className="form-input">
                  {PROVIDER_OPTIONS.map((pv) => <option key={pv} value={pv}>{pv}</option>)}
                </select>
                <input type="text" defaultValue={p.complete_model || "claude-sonnet-5"} placeholder="Model name" className="form-input" />
              </div>
            </FormField>
            <FormField label="Reranking Provider">
              <div className="grid gap-3 sm:grid-cols-2">
                <select defaultValue={p.rerank_provider || "openai"} className="form-input">
                  {PROVIDER_OPTIONS.map((pv) => <option key={pv} value={pv}>{pv}</option>)}
                </select>
                <input type="text" defaultValue={p.rerank_model || "gpt-4o-mini"} placeholder="Model name" className="form-input" />
              </div>
            </FormField>
            <FormField label="Synthesis Provider">
              <div className="grid gap-3 sm:grid-cols-2">
                <select defaultValue={p.synthesize_provider || "anthropic"} className="form-input">
                  {PROVIDER_OPTIONS.map((pv) => <option key={pv} value={pv}>{pv}</option>)}
                </select>
                <input type="text" defaultValue={p.synthesize_model || "claude-sonnet-5"} placeholder="Model name" className="form-input" />
              </div>
            </FormField>
          </SettingsCard>

          <SettingsCard title="API Keys" description="Provider credentials (stored encrypted)">
            <FormField label="Anthropic API Key">
              <input type="password" defaultValue={p.anthropic_api_key || "sk-ant-••••••••"} className="form-input" />
            </FormField>
            <FormField label="OpenAI API Key">
              <input type="password" defaultValue={p.openai_api_key || "sk-••••••••"} className="form-input" />
            </FormField>
            <FormField label="Ollama Base URL">
              <input type="url" defaultValue={p.ollama_base_url || "http://localhost:11434"} className="form-input" />
            </FormField>
          </SettingsCard>

          <SettingsCard title="Embedding Dimensions" description="Vector size for pgvector storage">
            <FormField label="Dimensions">
              <input type="number" defaultValue={p.embedding_dimensions || 3072} min={256} max={4096} className="form-input" />
            </FormField>
          </SettingsCard>
        </div>
      )}

      {/* Search */}
      {activeTab === "search" && !loading && (
        <div className="space-y-6">
          <SettingsCard title="RRF Fusion" description="Reciprocal Rank Fusion parameters">
            <FormField label="RRF K (smoothing)">
              <input type="number" defaultValue={s.rrf_k || 60} min={1} max={200} className="form-input" />
            </FormField>
            <FormField label="Rerank Top N">
              <input type="number" defaultValue={s.rerank_top_n || 10} min={1} max={50} className="form-input" />
            </FormField>
            <FormField label="Max Results Per Source">
              <input type="number" defaultValue={s.max_results_per_source || 3} min={1} max={20} className="form-input" />
            </FormField>
            <FormField label="Context Expansion Chunks">
              <input type="number" defaultValue={s.context_expansion_chunks || 2} min={0} max={10} className="form-input" />
            </FormField>
          </SettingsCard>

          <SettingsCard title="Retriever Weights" description="Relative importance of each retrieval strategy">
            {["vector", "fulltext", "thread_summary", "slack_fts", "wiki_vector", "code"].map((name) => (
              <FormField key={name} label={name.replace(/_/g, " ")}>
                <input type="number" defaultValue={1.0} min={0} max={5} step={0.1} className="form-input" />
              </FormField>
            ))}
          </SettingsCard>

          <SettingsCard title="Age Decay" description="Half-life for content relevance decay">
            <FormField label="Slack (days)">
              <input type="number" defaultValue={90} min={7} max={730} className="form-input" />
            </FormField>
            <FormField label="Wiki (days)">
              <input type="number" defaultValue={365} min={30} max={1825} className="form-input" />
            </FormField>
            <FormField label="Code (days)">
              <input type="number" defaultValue={180} min={30} max={1825} className="form-input" />
            </FormField>
          </SettingsCard>
        </div>
      )}

      {/* Authentication */}
      {activeTab === "auth" && !loading && (
        <div className="space-y-6">
          <SettingsCard title="OIDC Configuration" description="Single sign-on via OpenID Connect">
            <FormField label="Provider">
              <select defaultValue="google" className="form-input">
                <option value="google">Google</option>
                <option value="okta">Okta</option>
                <option value="azure">Azure AD</option>
                <option value="generic">Generic OIDC</option>
              </select>
            </FormField>
            <FormField label="Client ID">
              <input type="text" placeholder="your-client-id" className="form-input" />
            </FormField>
            <FormField label="Client Secret">
              <input type="password" placeholder="your-client-secret" className="form-input" />
            </FormField>
            <FormField label="Default Role">
              <select defaultValue="member" className="form-input">
                <option value="admin">Admin</option>
                <option value="member">Member</option>
                <option value="viewer">Viewer</option>
              </select>
            </FormField>
          </SettingsCard>

          <SettingsCard title="API Key Settings" description="Configure API key authentication">
            <ToggleField label="Allow API Key Authentication" description="Users can create API keys for programmatic access" defaultChecked={true} />
            <ToggleField label="Require Project Scope" description="API keys must be scoped to a specific project" defaultChecked={false} />
          </SettingsCard>
        </div>
      )}

      {/* Notifications */}
      {activeTab === "notifications" && !loading && (
        <div className="space-y-6">
          <SettingsCard title="Sync Notifications" description="Alerts for data source sync issues">
            <ToggleField label="Sync Failure Alerts" description="Notify admins when a source sync fails" defaultChecked={true} />
            <ToggleField label="Stale Source Warnings" description="Alert when a source hasn't synced in over 24 hours" defaultChecked={true} />
            <ToggleField label="New Source Notifications" description="Notify when a new data source is added" defaultChecked={false} />
          </SettingsCard>

          <SettingsCard title="Usage Notifications" description="Alerts for system usage">
            <ToggleField label="Rate Limit Warnings" description="Alert when users approach rate limits" defaultChecked={true} />
            <ToggleField label="Weekly Usage Report" description="Send a weekly summary of queries and usage" defaultChecked={true} />
          </SettingsCard>
        </div>
      )}

      {/* Save bar */}
      <div className="sticky bottom-4 flex justify-end">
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
  );
}

function SettingsCard({ title, description, children }: { title: string; description: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="border-b border-border px-6 py-4">
        <h2 className="text-sm font-semibold text-card-foreground">{title}</h2>
        <p className="mt-0.5 text-2xs text-muted-foreground">{description}</p>
      </div>
      <div className="space-y-5 px-6 py-5">{children}</div>
    </div>
  );
}

function FormField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1.5 sm:grid-cols-[200px_1fr] sm:items-center">
      <label className="text-2sm font-medium capitalize text-card-foreground">{label}</label>
      {children}
    </div>
  );
}

function ToggleField({ label, description, defaultChecked }: { label: string; description: string; defaultChecked: boolean }) {
  const [checked, setChecked] = useState(defaultChecked);
  return (
    <div className="flex items-center justify-between gap-4">
      <div>
        <p className="text-2sm font-medium text-card-foreground">{label}</p>
        <p className="text-2xs text-muted-foreground">{description}</p>
      </div>
      <button
        onClick={() => setChecked(!checked)}
        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors ${
          checked ? "bg-primary" : "bg-secondary"
        }`}
      >
        <span
          className={`pointer-events-none inline-block h-5 w-5 rounded-full bg-white shadow ring-0 transition-transform ${
            checked ? "translate-x-5" : "translate-x-0"
          }`}
        />
      </button>
    </div>
  );
}
