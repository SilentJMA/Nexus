"use client";

import { useState, useEffect } from "react";
import { fetchSettings, updateSettings, type AppSettings } from "@/lib/api";

const FALLBACK_PROVIDERS = ["anthropic", "openai", "ollama", "openrouter", "lmstudio"];

const PROVIDER_LABELS: Record<string, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  ollama: "Ollama (local)",
  openrouter: "OpenRouter",
  lmstudio: "LM Studio (local)",
};

const CAPABILITY_LABELS: Record<string, { label: string; desc: string }> = {
  embed: { label: "Embedding", desc: "Converts text into vector representations for semantic search" },
  distill: { label: "Distillation", desc: "Summarizes and condenses retrieved content" },
  rerank: { label: "Reranking", desc: "Re-scores search results by relevance to the query" },
  synthesize: { label: "Synthesis", desc: "Generates the final answer from evidence" },
};

const PROVIDER_DEFAULTS: Record<string, { needsKey: boolean; needsUrl: boolean; defaultUrl: string }> = {
  anthropic: { needsKey: true, needsUrl: false, defaultUrl: "" },
  openai: { needsKey: true, needsUrl: false, defaultUrl: "" },
  ollama: { needsKey: false, needsUrl: true, defaultUrl: "http://localhost:11434" },
  openrouter: { needsKey: true, needsUrl: false, defaultUrl: "" },
  lmstudio: { needsKey: false, needsUrl: true, defaultUrl: "http://localhost:1234/v1" },
};

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<"general" | "providers" | "search" | "auth" | "notifications">("general");
  const [saved, setSaved] = useState(false);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);

  const [notifPrefs, setNotifPrefs] = useState<Record<string, boolean>>({});
  const [authToggles, setAuthToggles] = useState({ allow_api_keys: true, require_project_scope: false });
  const setNotifPref = (key: string, value: boolean) => setNotifPrefs((p) => ({ ...p, [key]: value }));

  useEffect(() => {
    fetchSettings()
      .then((data) => {
        setSettings(data);
        if (data?.notifications?.prefs) setNotifPrefs(data.notifications.prefs);
      })
      .finally(() => setLoading(false));
  }, []);

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const handleSave = async () => {
    setSaving(true);
    setSaveError(null);

    try {
      const formRoot = document.querySelector("[data-settings-form]") as HTMLElement | null;
      if (!formRoot) return;

      const getValue = (name: string): string => {
        const el = formRoot.querySelector(`[data-field="${name}"]`) as HTMLInputElement | HTMLSelectElement | null;
        return el?.value ?? "";
      };

      const payload: Record<string, any> = {};

      if (activeTab === "providers") {
        const providers: Record<string, any> = {};
        for (const cap of ["embed", "distill", "rerank", "synthesize"]) {
          providers[cap] = {
            provider: getValue(`${cap}-provider`),
            model: getValue(`${cap}-model`),
            base_url: getValue(`${cap}-base_url`),
          };
        }
        payload.providers = providers;
      }

      if (activeTab === "search") {
        payload.search = {
          rrf_k: Number(getValue("rrf_k")) || 60,
          rerank_top_n: Number(getValue("rerank_top_n")) || 10,
          max_results_per_source: Number(getValue("max_results_per_source")) || 3,
          context_expansion_chunks: Number(getValue("context_expansion_chunks")) || 2,
          retriever_weights: Object.fromEntries(
            ["vector", "fulltext", "code"].map((name) => [name, Number(getValue(`weight-${name}`)) || 1.0])
          ),
          age_decay: {
            slack_half_life_days: Number(getValue("decay-slack")) || 90,
            wiki_half_life_days: Number(getValue("decay-wiki")) || 365,
            code_half_life_days: Number(getValue("decay-code")) || 180,
            custom_half_life_days: Number(getValue("decay-custom")) || 365,
          },
        };
      }

      if (activeTab === "general") {
        payload.server = {
          host: getValue("server-host") || "0.0.0.0",
          port: Number(getValue("server-port")) || 8000,
        };
      }

      if (activeTab === "notifications") {
        payload.notifications = notifPrefs;
      }

      await updateSettings(payload);
      const refreshed = await fetchSettings();
      if (refreshed) {
        setSettings(refreshed);
        if (refreshed.notifications?.prefs) setNotifPrefs(refreshed.notifications.prefs);
      }

      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const g = settings?.general || {};
  const p = settings?.llm_providers || {};
  const s = settings?.search || {};
  const a = settings?.auth || {};
  const n = settings?.notifications || {};

  const providers: string[] = p.available_providers || FALLBACK_PROVIDERS;
  const decay = s.age_decay || {};
  const weights = s.retriever_weights || {};

  const tabs = [
    { id: "general" as const, label: "General" },
    { id: "providers" as const, label: "LLM Providers" },
    { id: "search" as const, label: "Search" },
    { id: "auth" as const, label: "Authentication" },
    { id: "notifications" as const, label: "Notifications" },
  ];

  return (
    <div className="mx-auto max-w-4xl space-y-6" data-settings-form>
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
          <SettingsCard title="Provider Routing" description="Map each AI capability to a provider, model, and optional base URL">
            {Object.entries(CAPABILITY_LABELS).map(([cap, { label, desc }]) => {
              const capConfig = p[cap] || {};
              return (
                <div key={cap} className="space-y-2 rounded-lg border border-border/50 p-4">
                  <div>
                    <p className="text-2sm font-semibold text-card-foreground">{label}</p>
                    <p className="text-2xs text-muted-foreground">{desc}</p>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div>
                      <label className="mb-1 block text-2xs font-medium text-muted-foreground">Provider</label>
                      <select defaultValue={capConfig.provider || "openai"} data-field={`${cap}-provider`} className="form-input">
                        {providers.map((pv) => (
                          <option key={pv} value={pv}>{PROVIDER_LABELS[pv] || pv}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="mb-1 block text-2xs font-medium text-muted-foreground">Model</label>
                      <input type="text" defaultValue={capConfig.model || ""} placeholder="Model name" data-field={`${cap}-model`} className="form-input" />
                    </div>
                    <div>
                      <label className="mb-1 block text-2xs font-medium text-muted-foreground">Base URL (optional)</label>
                      <input type="url" defaultValue={capConfig.base_url || ""} placeholder="Override default endpoint" data-field={`${cap}-base_url`} className="form-input" />
                    </div>
                  </div>
                  {cap === "embed" && capConfig.provider === "anthropic" && (
                    <p className="text-2xs text-amber-500">
                      Anthropic does not provide embeddings. Choose openai, ollama, lmstudio, or openrouter.
                    </p>
                  )}
                </div>
              );
            })}
          </SettingsCard>

          <SettingsCard title="Provider Credentials" description="API keys and endpoints for each provider">
            <FormField label="OpenAI API Key">
              <input type="password" placeholder="sk-..." className="form-input" />
            </FormField>
            <FormField label="Anthropic API Key">
              <input type="password" placeholder="sk-ant-..." className="form-input" />
            </FormField>
            <FormField label="OpenRouter API Key">
              <input type="password" placeholder="sk-or-v1-..." className="form-input" />
            </FormField>
            <FormField label="Ollama Base URL">
              <input type="url" defaultValue="http://localhost:11434" className="form-input" />
            </FormField>
            <FormField label="LM Studio Base URL">
              <input type="url" defaultValue="http://localhost:1234/v1" className="form-input" />
            </FormField>
          </SettingsCard>

          <SettingsCard title="Embedding Dimensions" description="Vector size for pgvector storage">
            <FormField label="Dimensions">
              <input type="number" defaultValue={p.embedding_dimensions || 1536} min={256} max={4096} className="form-input" />
            </FormField>
          </SettingsCard>

          <div className="rounded-lg border border-border/50 bg-card/50 px-4 py-3">
            <p className="text-2xs text-muted-foreground">
              <span className="font-medium text-card-foreground">Supported providers:</span>{" "}
              OpenAI, Anthropic, Ollama (local), LM Studio (local), and OpenRouter (multi-model aggregator).
              Any OpenAI-compatible API can be used by selecting OpenAI and overriding the Base URL.
            </p>
          </div>
        </div>
      )}

      {/* Search */}
      {activeTab === "search" && !loading && (
        <div className="space-y-6">
          <SettingsCard title="RRF Fusion" description="Reciprocal Rank Fusion parameters">
            <FormField label="RRF K (smoothing)">
              <input type="number" defaultValue={s.rrf_k || 60} min={1} max={200} data-field="rrf_k" className="form-input" />
            </FormField>
            <FormField label="Rerank Top N">
              <input type="number" defaultValue={s.rerank_top_n || 10} min={1} max={50} data-field="rerank_top_n" className="form-input" />
            </FormField>
            <FormField label="Max Results Per Source">
              <input type="number" defaultValue={s.max_results_per_source || 3} min={1} max={20} data-field="max_results_per_source" className="form-input" />
            </FormField>
            <FormField label="Context Expansion Chunks">
              <input type="number" defaultValue={s.context_expansion_chunks || 2} min={0} max={10} data-field="context_expansion_chunks" className="form-input" />
            </FormField>
          </SettingsCard>

          <SettingsCard title="Retriever Weights" description="Relative importance of each retrieval strategy">
            {["vector", "fulltext", "code"].map((name) => (
              <FormField key={name} label={name.replace(/_/g, " ")}>
                <input type="number" defaultValue={weights[name] ?? 1.0} min={0} max={5} step={0.1} data-field={`weight-${name}`} className="form-input" />
              </FormField>
            ))}
          </SettingsCard>

          <SettingsCard title="Age Decay" description="Half-life in days — older content scores lower">
            <FormField label="Slack (days)">
              <input type="number" defaultValue={decay.slack_half_life_days || 90} min={7} max={730} data-field="decay-slack" className="form-input" />
            </FormField>
            <FormField label="Wiki (days)">
              <input type="number" defaultValue={decay.wiki_half_life_days || 365} min={30} max={1825} data-field="decay-wiki" className="form-input" />
            </FormField>
            <FormField label="Code (days)">
              <input type="number" defaultValue={decay.code_half_life_days || 180} min={30} max={1825} data-field="decay-code" className="form-input" />
            </FormField>
            <FormField label="Custom / Documents (days)">
              <input type="number" defaultValue={decay.custom_half_life_days || 365} min={30} max={1825} data-field="decay-custom" className="form-input" />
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
            <ToggleField label="Allow API Key Authentication" description="Users can create API keys for programmatic access" checked={authToggles.allow_api_keys} onChange={(v) => setAuthToggles((t) => ({ ...t, allow_api_keys: v }))} />
            <ToggleField label="Require Project Scope" description="API keys must be scoped to a specific project" checked={authToggles.require_project_scope} onChange={(v) => setAuthToggles((t) => ({ ...t, require_project_scope: v }))} />
          </SettingsCard>
        </div>
      )}

      {/* Notifications */}
      {activeTab === "notifications" && !loading && (
        <div className="space-y-6">
          <SettingsCard title="Sync Notifications" description="Alerts for data source sync issues">
            <ToggleField label="Sync Failure Alerts" description="Notify when a source sync fails" checked={notifPrefs.sync_failures ?? true} onChange={(v) => setNotifPref("sync_failures", v)} />
            <ToggleField label="Stale Source Warnings" description="Alert when a scheduled source hasn't synced in over 24 hours" checked={notifPrefs.stale_sources ?? true} onChange={(v) => setNotifPref("stale_sources", v)} />
            <ToggleField label="New Source Notifications" description="Notify when a new data source is added" checked={notifPrefs.new_sources ?? false} onChange={(v) => setNotifPref("new_sources", v)} />
          </SettingsCard>

          <SettingsCard title="Usage Notifications" description="Alerts for system usage">
            <ToggleField label="Rate Limit Warnings" description="Alert when you approach rate limits" checked={notifPrefs.rate_limits ?? true} onChange={(v) => setNotifPref("rate_limits", v)} />
            <ToggleField label="Weekly Usage Report" description="Include a weekly summary of queries and usage" checked={notifPrefs.weekly_report ?? true} onChange={(v) => setNotifPref("weekly_report", v)} />
          </SettingsCard>
        </div>
      )}

      {/* Save bar */}
      <div className="sticky bottom-4 flex items-center justify-end gap-3">
        {saveError && (
          <p className="text-2sm text-red-500">{saveError}</p>
        )}
        <button
          onClick={handleSave}
          disabled={saving}
          className={`inline-flex items-center gap-2 rounded-lg px-6 py-2.5 text-2sm font-medium text-primary-foreground shadow-lg transition-all ${
            saved ? "bg-success" : saving ? "bg-primary/70" : "bg-primary hover:opacity-90"
          }`}
        >
          {saved ? (
            <>
              <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" />
              </svg>
              Saved
            </>
          ) : saving ? (
            "Saving..."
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

function ToggleField({
  label,
  description,
  checked,
  onChange,
}: {
  label: string;
  description: string;
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4">
      <div>
        <p className="text-2sm font-medium text-card-foreground">{label}</p>
        <p className="text-2xs text-muted-foreground">{description}</p>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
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
