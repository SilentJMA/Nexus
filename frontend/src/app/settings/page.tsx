"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  fetchSettings,
  updateSettings,
  testProvider,
  fetchProjects,
  fetchMe,
  fetchProviderModels,
  type AppSettings,
  type ProviderTestResult,
} from "@/lib/api";

// ---------------------------------------------------------------------------
// Static metadata
// ---------------------------------------------------------------------------

const FALLBACK_PROVIDERS = ["anthropic", "openai", "ollama", "openrouter", "lmstudio"];

const PROVIDER_META: Record<
  string,
  { label: string; needsKey: boolean; defaultUrl: string; keyPlaceholder: string; models: Partial<Record<Capability, string[]>> }
> = {
  anthropic: {
    label: "Anthropic",
    needsKey: true,
    defaultUrl: "",
    keyPlaceholder: "sk-ant-…",
    models: {
      distill: ["claude-sonnet-5", "claude-haiku-4-5-20251001"],
      rerank: ["claude-haiku-4-5-20251001"],
      synthesize: ["claude-sonnet-5", "claude-opus-5"],
    },
  },
  openai: {
    label: "OpenAI",
    needsKey: true,
    defaultUrl: "",
    keyPlaceholder: "sk-…",
    models: {
      embed: ["text-embedding-3-small", "text-embedding-3-large"],
      distill: ["gpt-4o-mini", "gpt-4.1-mini"],
      rerank: ["gpt-4o-mini"],
      synthesize: ["gpt-4o", "gpt-4.1"],
    },
  },
  openrouter: {
    label: "OpenRouter",
    needsKey: true,
    defaultUrl: "",
    keyPlaceholder: "sk-or-v1-…",
    models: {
      embed: ["openai/text-embedding-3-small", "openai/text-embedding-3-large"],
      distill: ["anthropic/claude-3.5-haiku", "openai/gpt-4o-mini"],
      rerank: ["openai/gpt-4o-mini", "anthropic/claude-3.5-haiku"],
      synthesize: ["anthropic/claude-sonnet-4", "openai/gpt-4o"],
    },
  },
  ollama: {
    label: "Ollama (local)",
    needsKey: false,
    defaultUrl: "http://localhost:11434",
    keyPlaceholder: "not required",
    models: {
      embed: ["nomic-embed-text", "mxbai-embed-large"],
      distill: ["llama3.1", "qwen2.5"],
      rerank: ["llama3.1"],
      synthesize: ["llama3.1", "qwen2.5"],
    },
  },
  lmstudio: {
    label: "LM Studio (local)",
    needsKey: false,
    defaultUrl: "http://localhost:1234/v1",
    keyPlaceholder: "not required",
    models: {},
  },
};

type Capability = "embed" | "distill" | "rerank" | "synthesize";

const CAPABILITIES: { id: Capability; label: string; desc: string; hint: string }[] = [
  { id: "embed", label: "Embedding", desc: "Turns text into vectors for semantic search.", hint: "Changing the embedding model requires re-syncing sources so stored vectors match." },
  { id: "distill", label: "Distillation", desc: "Summarises Slack threads and long documents during ingestion.", hint: "A small, fast model is ideal here." },
  { id: "rerank", label: "Reranking", desc: "Re-scores the top search hits for relevance.", hint: "Only runs when there are 5+ results; keep it fast or disable it in Search." },
  { id: "synthesize", label: "Synthesis", desc: "Writes the final answer from the evidence.", hint: "This model determines answer quality and latency the most." },
];

const RETRIEVERS: { id: string; label: string; desc: string }[] = [
  { id: "vector", label: "Vector", desc: "Semantic similarity across all sources" },
  { id: "fulltext", label: "Full-text", desc: "Keyword match with IDF boosting" },
  { id: "code", label: "Code", desc: "Semantic search scoped to repositories" },
  { id: "wiki_vector", label: "Wiki", desc: "Semantic search scoped to wikis/docs" },
  { id: "slack_fts", label: "Slack messages", desc: "Keyword search over Slack" },
  { id: "thread_summary", label: "Slack threads", desc: "Distilled thread summaries" },
];

const OIDC_PRESETS: Record<string, { label: string; issuer: string; audienceHint: string }> = {
  google: { label: "Google", issuer: "https://accounts.google.com", audienceHint: "Your OAuth client ID" },
  okta: { label: "Okta", issuer: "https://<org>.okta.com/oauth2/default", audienceHint: "api://default" },
  azure: { label: "Microsoft Entra ID", issuer: "https://login.microsoftonline.com/<tenant>/v2.0", audienceHint: "Application (client) ID" },
  generic: { label: "Generic OIDC", issuer: "https://issuer.example.com", audienceHint: "Audience / client ID" },
};

// ---------------------------------------------------------------------------
// Form model
// ---------------------------------------------------------------------------

interface ProviderForm { provider: string; model: string; api_key: string; base_url: string; has_key: boolean }

interface SettingsForm {
  app: { name: string; url: string; default_project_id: string; query_log_retention_days: number; audit_log_retention_days: number };
  server: { host: string; port: number; log_level: string; cors_origins: string };
  providers: Record<Capability, ProviderForm>;
  search: {
    rrf_k: number; rerank_top_n: number; rerank_enabled: boolean; rerank_timeout_s: number;
    max_results_per_source: number; context_expansion_chunks: number;
    context_expansion_top_n: number;
    synthesis_max_chars_per_item: number; synthesis_max_total_chars: number;
    retriever_weights: Record<string, number>;
    age_decay: Record<string, number>;
    answer_cache: {
      enabled: boolean; project_ids: string[]; similarity_threshold: number;
      ttl_seconds: number; max_entries_per_scope: number;
    };
  };
  auth: {
    oidc_provider: string; oidc_issuer: string; oidc_audience: string; oidc_jwks_url: string;
    oidc_client_id: string; oidc_client_secret: string; has_client_secret: boolean;
    default_role: string; allow_api_keys: boolean; require_project_scope: boolean; mode: string;
    invite_expiry_days: number; invite_allowed_domains: string;
  };
  notifications: Record<string, boolean>;
}

type Section = keyof SettingsForm;

function toForm(s: AppSettings): SettingsForm {
  const g = s.general || {};
  const p = s.llm_providers || {};
  const q = s.search || {};
  const a = s.auth || {};
  const cap = (c: Capability): ProviderForm => ({
    provider: p[c]?.provider || "openai",
    model: p[c]?.model || "",
    api_key: "",
    base_url: p[c]?.base_url || "",
    has_key: Boolean(p[c]?.has_key),
  });
  return {
    app: {
      name: g.instance_name || "Nexus",
      url: g.instance_url || "",
      default_project_id: g.default_project_id || "",
      query_log_retention_days: Number(g.query_log_retention_days || 90),
      audit_log_retention_days: Number(g.audit_log_retention_days || 365),
    },
    server: {
      host: g.host || "0.0.0.0",
      port: Number(g.port || 8000),
      log_level: g.log_level || "info",
      cors_origins: (g.cors_origins || []).join("\n"),
    },
    providers: { embed: cap("embed"), distill: cap("distill"), rerank: cap("rerank"), synthesize: cap("synthesize") },
    search: {
      rrf_k: Number(q.rrf_k ?? 60),
      rerank_top_n: Number(q.rerank_top_n ?? 10),
      rerank_enabled: q.rerank_enabled ?? true,
      rerank_timeout_s: Number(q.rerank_timeout_s ?? 4),
      max_results_per_source: Number(q.max_results_per_source ?? 3),
      context_expansion_chunks: Number(q.context_expansion_chunks ?? 2),
      context_expansion_top_n: Number(q.context_expansion_top_n ?? 10),
      synthesis_max_chars_per_item: Number(q.synthesis_max_chars_per_item ?? 2000),
      synthesis_max_total_chars: Number(q.synthesis_max_total_chars ?? 14000),
      retriever_weights: Object.fromEntries(RETRIEVERS.map((r) => [r.id, Number(q.retriever_weights?.[r.id] ?? 1)])),
      age_decay: {
        slack_half_life_days: Number(q.age_decay?.slack_half_life_days ?? 90),
        wiki_half_life_days: Number(q.age_decay?.wiki_half_life_days ?? 365),
        code_half_life_days: Number(q.age_decay?.code_half_life_days ?? 180),
        custom_half_life_days: Number(q.age_decay?.custom_half_life_days ?? 365),
      },
      answer_cache: {
        enabled: q.answer_cache?.enabled ?? false,
        project_ids: Array.isArray(q.answer_cache?.project_ids) ? q.answer_cache.project_ids.map(String) : [],
        similarity_threshold: Number(q.answer_cache?.similarity_threshold ?? 0.97),
        ttl_seconds: Number(q.answer_cache?.ttl_seconds ?? 3600),
        max_entries_per_scope: Number(q.answer_cache?.max_entries_per_scope ?? 32),
      },
    },
    auth: {
      oidc_provider: a.oidc_provider || "",
      oidc_issuer: a.oidc_issuer || "",
      oidc_audience: a.oidc_audience || "",
      oidc_jwks_url: a.oidc_jwks_url || "",
      oidc_client_id: a.oidc_client_id || "",
      oidc_client_secret: "",
      has_client_secret: Boolean(a.has_client_secret),
      default_role: a.default_role || "member",
      allow_api_keys: a.allow_api_keys ?? true,
      require_project_scope: a.require_project_scope ?? false,
      mode: a.mode || "api_key",
      invite_expiry_days: Number(a.invite_expiry_days ?? 7),
      invite_allowed_domains: (a.invite_allowed_domains || []).join("\n"),
    },
    notifications: { ...(s.notifications?.prefs || {}) },
  };
}

function sectionPayload(section: Section, f: SettingsForm): Record<string, any> {
  switch (section) {
    case "app":
      return { app: f.app };
    case "server":
      return { server: { ...f.server, cors_origins: f.server.cors_origins.split(/[\n,]/).map((x) => x.trim()).filter(Boolean) } };
    case "providers":
      return {
        providers: Object.fromEntries(
          (Object.keys(f.providers) as Capability[]).map((c) => [
            c,
            { provider: f.providers[c].provider, model: f.providers[c].model, base_url: f.providers[c].base_url, api_key: f.providers[c].api_key },
          ]),
        ),
      };
    case "search":
      return { search: f.search };
    case "auth": {
      const { has_client_secret: _h, mode: _m, invite_allowed_domains, ...rest } = f.auth;
      return {
        auth: {
          ...rest,
          invite_allowed_domains: invite_allowed_domains.split(/[\n,]/).map((x) => x.trim().replace(/^@/, "")).filter(Boolean),
        },
      };
    }
    case "notifications":
      return { notifications: f.notifications };
  }
}

const TABS: { id: string; label: string; sections: Section[]; icon: string }[] = [
  { id: "general", label: "General", sections: ["app", "server"], icon: "M9.594 3.94c.09-.542.56-.94 1.11-.94h2.593c.55 0 1.02.398 1.11.94l.213 1.281c.063.374.313.686.645.87.074.04.147.083.22.127.325.196.72.257 1.075.124l1.217-.456a1.125 1.125 0 0 1 1.37.49l1.296 2.247a1.125 1.125 0 0 1-.26 1.431l-1.003.827c-.293.241-.438.613-.43.992a7.723 7.723 0 0 1 0 .255c-.008.378.137.75.43.991l1.004.827c.424.35.534.955.26 1.43l-1.298 2.247a1.125 1.125 0 0 1-1.369.491l-1.217-.456c-.355-.133-.75-.072-1.076.124a6.47 6.47 0 0 1-.22.128c-.331.183-.581.495-.644.869l-.213 1.281c-.09.543-.56.94-1.11.94h-2.594c-.55 0-1.019-.398-1.11-.94l-.213-1.281c-.062-.374-.312-.686-.644-.87a6.52 6.52 0 0 1-.22-.127c-.325-.196-.72-.257-1.076-.124l-1.217.456a1.125 1.125 0 0 1-1.369-.49l-1.297-2.247a1.125 1.125 0 0 1 .26-1.431l1.004-.827c.292-.24.437-.613.43-.991a6.932 6.932 0 0 1 0-.255c.007-.38-.138-.751-.43-.992l-1.004-.827a1.125 1.125 0 0 1-.26-1.43l1.297-2.247a1.125 1.125 0 0 1 1.37-.491l1.216.456c.356.133.751.072 1.076-.124.072-.044.146-.086.22-.128.332-.183.582-.495.644-.869l.214-1.28Z" },
  { id: "providers", label: "LLM Providers", sections: ["providers"], icon: "M8.25 3v1.5M4.5 8.25H3m18 0h-1.5M4.5 12H3m18 0h-1.5m-15 3.75H3m18 0h-1.5M8.25 19.5V21M12 3v1.5m0 15V21m3.75-18v1.5m0 15V21m-9-1.5h10.5a2.25 2.25 0 0 0 2.25-2.25V6.75a2.25 2.25 0 0 0-2.25-2.25H6.75A2.25 2.25 0 0 0 4.5 6.75v10.5a2.25 2.25 0 0 0 2.25 2.25Z" },
  { id: "search", label: "Search", sections: ["search"], icon: "m21 21-5.197-5.197m0 0A7.5 7.5 0 1 0 5.196 5.196a7.5 7.5 0 0 0 10.607 10.607Z" },
  { id: "auth", label: "Authentication", sections: ["auth"], icon: "M16.5 10.5V6.75a4.5 4.5 0 1 0-9 0v3.75m-.75 11.25h10.5a2.25 2.25 0 0 0 2.25-2.25v-6.75a2.25 2.25 0 0 0-2.25-2.25H6.75a2.25 2.25 0 0 0-2.25 2.25v6.75a2.25 2.25 0 0 0 2.25 2.25Z" },
  { id: "notifications", label: "Notifications", sections: ["notifications"], icon: "M14.857 17.082a23.848 23.848 0 0 0 5.454-1.31A8.967 8.967 0 0 1 18 9.75V9A6 6 0 0 0 6 9v.75a8.967 8.967 0 0 1-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 0 1-5.714 0m5.714 0a3 3 0 1 1-5.714 0" },
];

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState("general");
  const [baseline, setBaseline] = useState<SettingsForm | null>(null);
  const [form, setForm] = useState<SettingsForm | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [isAdmin, setIsAdmin] = useState(true);
  const [projects, setProjects] = useState<{ id: string; name: string }[]>([]);
  const [tests, setTests] = useState<Partial<Record<Capability, { running: boolean; result?: ProviderTestResult }>>>({});
  const [models, setModels] = useState<Record<string, { loading: boolean; list: string[]; error?: string }>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    const data = await fetchSettings();
    if (!data) {
      setLoadError("Could not load settings from the backend.");
    } else {
      const f = toForm(data);
      setBaseline(f);
      setForm(f);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    load();
    fetchProjects().then((p) => setProjects(p.map((x) => ({ id: x.id, name: x.name })))).catch(() => undefined);
    fetchMe().then((u) => u && setIsAdmin(u.role === "admin"));
  }, [load]);

  const dirtySections = useMemo(() => {
    if (!form || !baseline) return new Set<Section>();
    const dirty = new Set<Section>();
    (Object.keys(form) as Section[]).forEach((k) => {
      if (JSON.stringify(form[k]) !== JSON.stringify(baseline[k])) dirty.add(k);
    });
    return dirty;
  }, [form, baseline]);
  const isDirty = dirtySections.size > 0;

  useEffect(() => {
    if (!isDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [isDirty]);

  const update = <K extends Section>(section: K, patch: Partial<SettingsForm[K]>) =>
    setForm((f) => (f ? { ...f, [section]: { ...f[section], ...patch } } : f));

  const validation = useMemo(() => {
    const errors: string[] = [];
    if (!form) return errors;
    if (form.server.port < 1 || form.server.port > 65535) errors.push("Server port must be between 1 and 65535.");
    if (form.search.rrf_k < 1) errors.push("RRF K must be at least 1.");
    if (form.search.rerank_top_n < 1) errors.push("Rerank top N must be at least 1.");
    if (form.providers.embed.provider === "anthropic") errors.push("Anthropic does not offer embeddings. Pick another provider for Embedding.");
    (Object.keys(form.providers) as Capability[]).forEach((c) => {
      if (!form.providers[c].model.trim()) errors.push(`${CAPABILITIES.find((x) => x.id === c)?.label} needs a model name.`);
    });
    if (form.app.url && !/^https?:\/\//.test(form.app.url)) errors.push("Instance URL must start with http:// or https://.");
    return errors;
  }, [form]);

  const handleSave = async () => {
    if (!form || !isDirty) return;
    if (validation.length) {
      setSaveError(validation[0]);
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      const payload: Record<string, any> = {};
      dirtySections.forEach((s) => Object.assign(payload, sectionPayload(s, form)));
      const refreshed = await updateSettings(payload);
      const f = toForm(refreshed);
      setBaseline(f);
      setForm(f);
      setSavedAt(Date.now());
      setTimeout(() => setSavedAt(null), 2500);
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const handleReset = () => baseline && setForm(baseline);

  const runTest = async (cap: Capability) => {
    if (!form) return;
    const pf = form.providers[cap];
    setTests((t) => ({ ...t, [cap]: { running: true } }));
    const result = await testProvider({ capability: cap, provider: pf.provider, model: pf.model, api_key: pf.api_key, base_url: pf.base_url });
    setTests((t) => ({ ...t, [cap]: { running: false, result } }));
  };

  // Models fetched live from a provider are cached by provider + base_url, so
  // every capability using that provider can pick from the same list.
  const modelKey = (pf: ProviderForm) => `${pf.provider}|${pf.base_url}`;

  const loadModels = async (cap: Capability) => {
    if (!form) return;
    const pf = form.providers[cap];
    const key = modelKey(pf);
    setModels((m) => ({ ...m, [key]: { ...(m[key] || { list: [] }), loading: true, error: undefined } }));
    const res = await fetchProviderModels({ provider: pf.provider, api_key: pf.api_key, base_url: pf.base_url });
    setModels((m) => ({ ...m, [key]: { loading: false, list: res.models || [], error: res.ok ? undefined : res.error } }));
  };

  const tabIsDirty = (tabId: string) => TABS.find((t) => t.id === tabId)?.sections.some((s) => dirtySections.has(s)) ?? false;

  return (
    <div className="mx-auto max-w-6xl">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">Settings</h1>
          <p className="mt-1 text-2sm text-muted-foreground">
            Instance-wide configuration is written to <code className="rounded bg-secondary px-1 py-0.5 font-mono text-2xs">config.yaml</code> and applied immediately. Notification preferences are per user.
          </p>
        </div>
        {!isAdmin && (
          <span className="rounded-md bg-warning/10 px-2.5 py-1 text-2xs font-medium text-warning">
            Read-only: only admins can change instance settings
          </span>
        )}
      </div>

      {loadError && (
        <div className="mb-6 flex items-center justify-between rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-2sm text-destructive">
          {loadError}
          <button onClick={load} className="font-medium underline">Retry</button>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[220px_1fr]">
        {/* Side nav */}
        <nav className="flex gap-1 overflow-x-auto rounded-xl border border-border bg-card p-1.5 lg:sticky lg:top-6 lg:flex-col lg:self-start">
          {TABS.map((tab) => {
            const active = activeTab === tab.id;
            const dirty = tabIsDirty(tab.id);
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-left text-2sm font-medium transition-colors ${
                  active ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                }`}
              >
                <svg className="h-4 w-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.6}>
                  <path strokeLinecap="round" strokeLinejoin="round" d={tab.icon} />
                </svg>
                <span className="flex-1">{tab.label}</span>
                {dirty && <span className={`h-1.5 w-1.5 rounded-full ${active ? "bg-primary-foreground" : "bg-warning"}`} title="Unsaved changes" />}
              </button>
            );
          })}
        </nav>

        {/* Content */}
        <div className="min-w-0 space-y-6 pb-24">
          {loading || !form ? (
            <div className="space-y-4">
              {[0, 1].map((i) => (
                <div key={i} className="h-40 animate-pulse rounded-xl border border-border bg-card" />
              ))}
            </div>
          ) : (
            <fieldset disabled={!isAdmin && activeTab !== "notifications"} className="space-y-6 disabled:opacity-80">
              {activeTab === "general" && (
                <>
                  <Card title="Instance" description="How this deployment identifies itself.">
                    <Field label="Instance name" help="Shown in the header and in notification emails.">
                      <input className="form-input" value={form.app.name} onChange={(e) => update("app", { name: e.target.value })} />
                    </Field>
                    <Field label="Public URL" help="Used to build links in notifications and MCP responses.">
                      <input className="form-input" type="url" placeholder="https://kb.example.com" value={form.app.url} onChange={(e) => update("app", { url: e.target.value })} />
                    </Field>
                    <Field label="Default project" help="Pre-selected scope for new users and the MCP server.">
                      <select className="form-input" value={form.app.default_project_id} onChange={(e) => update("app", { default_project_id: e.target.value })}>
                        <option value="">All projects</option>
                        {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                      </select>
                    </Field>
                  </Card>

                  <Card title="Data retention" description="Rows older than these limits are purged hourly by the backend.">
                    <Field label="Query log" help="Powers the Analytics page.">
                      <select className="form-input" value={form.app.query_log_retention_days} onChange={(e) => update("app", { query_log_retention_days: Number(e.target.value) })}>
                        {[30, 60, 90, 180, 365].map((d) => <option key={d} value={d}>{d === 365 ? "1 year" : `${d} days`}</option>)}
                      </select>
                    </Field>
                    <Field label="Audit log" help="Key creation, source changes, settings updates.">
                      <select className="form-input" value={form.app.audit_log_retention_days} onChange={(e) => update("app", { audit_log_retention_days: Number(e.target.value) })}>
                        {[90, 180, 365, 730].map((d) => <option key={d} value={d}>{d >= 365 ? `${d / 365} year${d > 365 ? "s" : ""}` : `${d} days`}</option>)}
                      </select>
                    </Field>
                  </Card>

                  <Card title="Server" description="Network settings for the FastAPI backend. Host and port take effect on the next restart.">
                    <div className="grid gap-4 sm:grid-cols-2">
                      <Field label="Bind host" stacked>
                        <input className="form-input font-mono" value={form.server.host} onChange={(e) => update("server", { host: e.target.value })} />
                      </Field>
                      <Field label="Port" stacked>
                        <input className="form-input font-mono" type="number" min={1} max={65535} value={form.server.port} onChange={(e) => update("server", { port: Number(e.target.value) })} />
                      </Field>
                    </div>
                    <Field label="Log level" stacked>
                      <select className="form-input sm:max-w-xs" value={form.server.log_level} onChange={(e) => update("server", { log_level: e.target.value })}>
                        {["debug", "info", "warning", "error"].map((l) => <option key={l} value={l}>{l}</option>)}
                      </select>
                    </Field>
                    <Field label="Allowed origins (CORS)" help="One origin per line. The web UI origin must be listed." stacked>
                      <textarea className="form-input min-h-[80px] font-mono text-2sm" value={form.server.cors_origins} onChange={(e) => update("server", { cors_origins: e.target.value })} />
                    </Field>
                  </Card>
                </>
              )}

              {activeTab === "providers" && (
                <>
                  <Card title="Capability routing" description="Each stage of the pipeline can use a different provider and model. Keys are stored in config.yaml and never returned to the browser.">
                    <div className="space-y-4">
                      {CAPABILITIES.map((cap) => {
                        const pf = form.providers[cap.id];
                        const meta = PROVIDER_META[pf.provider] || PROVIDER_META.openai;
                        const suggestions = meta.models[cap.id] || [];
                        const test = tests[cap.id];
                        const embedWarning = cap.id === "embed" && pf.provider === "anthropic";
                        return (
                          <div key={cap.id} className="rounded-xl border border-border bg-background/40 p-4">
                            <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
                              <div>
                                <p className="text-sm font-semibold text-card-foreground">{cap.label}</p>
                                <p className="text-2xs text-muted-foreground">{cap.desc}</p>
                              </div>
                              <div className="flex items-center gap-2">
                                {test?.result && !test.running && (
                                  <span className={`max-w-[260px] truncate rounded-md px-2 py-1 text-2xs font-medium ${test.result.ok ? "bg-success/10 text-success" : "bg-destructive/10 text-destructive"}`} title={test.result.detail || test.result.error}>
                                    {test.result.ok ? `OK · ${test.result.latency_ms} ms · ${test.result.detail}` : test.result.error}
                                  </span>
                                )}
                                <button
                                  type="button"
                                  onClick={() => runTest(cap.id)}
                                  disabled={test?.running || !pf.model}
                                  className="rounded-lg border border-border bg-card px-3 py-1.5 text-2xs font-medium text-foreground hover:border-primary/40 disabled:opacity-50"
                                >
                                  {test?.running ? "Testing…" : "Test connection"}
                                </button>
                              </div>
                            </div>
                            <div className="grid gap-4 lg:grid-cols-2">
                              <Labeled label="Provider">
                                <select
                                  className="form-input"
                                  value={pf.provider}
                                  onChange={(e) => {
                                    const next = e.target.value;
                                    const m = PROVIDER_META[next];
                                    update("providers", {
                                      [cap.id]: { ...pf, provider: next, base_url: m && !m.needsKey ? m.defaultUrl : pf.base_url, has_key: false },
                                    } as Partial<SettingsForm["providers"]>);
                                  }}
                                >
                                  {FALLBACK_PROVIDERS.map((pv) => <option key={pv} value={pv}>{PROVIDER_META[pv]?.label || pv}</option>)}
                                </select>
                              </Labeled>
                              <Labeled label="Model">
                                {(() => {
                                  const fetched = models[modelKey(pf)];
                                  const fetchedList = fetched?.list || [];
                                  const options = Array.from(new Set([...fetchedList, ...suggestions]));
                                  return (
                                    <div className="space-y-1.5">
                                      <div className="flex gap-1.5">
                                        <select
                                          className="form-input min-w-0 flex-1 font-mono"
                                          value={options.includes(pf.model) ? pf.model : ""}
                                          onChange={(e) => e.target.value && update("providers", { [cap.id]: { ...pf, model: e.target.value } } as Partial<SettingsForm["providers"]>)}
                                        >
                                          <option value="">{options.length ? "Pick a model…" : "Load models to pick…"}</option>
                                          {fetchedList.length > 0 && (
                                            <optgroup label="Available from provider">
                                              {fetchedList.map((m) => <option key={m} value={m}>{m}</option>)}
                                            </optgroup>
                                          )}
                                          {suggestions.filter((m) => !fetchedList.includes(m)).length > 0 && (
                                            <optgroup label="Common">
                                              {suggestions.filter((m) => !fetchedList.includes(m)).map((m) => <option key={m} value={m}>{m}</option>)}
                                            </optgroup>
                                          )}
                                        </select>
                                        <button
                                          type="button"
                                          onClick={() => loadModels(cap.id)}
                                          disabled={fetched?.loading}
                                          title="Fetch the live model list from this provider"
                                          className="shrink-0 rounded-lg border border-border bg-card px-2.5 text-2xs font-medium text-foreground hover:border-primary/40 disabled:opacity-50"
                                        >
                                          {fetched?.loading ? "…" : "Load"}
                                        </button>
                                      </div>
                                      <input
                                        className="form-input font-mono"
                                        value={pf.model}
                                        placeholder={suggestions[0] || "or type a model name"}
                                        onChange={(e) => update("providers", { [cap.id]: { ...pf, model: e.target.value } } as Partial<SettingsForm["providers"]>)}
                                      />
                                      {fetched?.error && <p className="text-2xs text-destructive">{fetched.error}</p>}
                                      {fetched && !fetched.error && !fetched.loading && (
                                        <p className="text-2xs text-muted-foreground">{fetchedList.length} models available</p>
                                      )}
                                    </div>
                                  );
                                })()}
                              </Labeled>
                              <Labeled label={meta.needsKey ? "API key" : "API key (optional)"}>
                                <input
                                  className="form-input font-mono"
                                  type="password"
                                  autoComplete="off"
                                  placeholder={pf.has_key ? "•••••••• configured (enter to replace)" : meta.keyPlaceholder}
                                  value={pf.api_key}
                                  onChange={(e) => update("providers", { [cap.id]: { ...pf, api_key: e.target.value } } as Partial<SettingsForm["providers"]>)}
                                />
                              </Labeled>
                              <Labeled label="Base URL">
                                <input
                                  className="form-input font-mono"
                                  placeholder={meta.defaultUrl || "provider default"}
                                  value={pf.base_url}
                                  onChange={(e) => update("providers", { [cap.id]: { ...pf, base_url: e.target.value } } as Partial<SettingsForm["providers"]>)}
                                />
                              </Labeled>
                            </div>
                            <p className={`mt-2 text-2xs ${embedWarning ? "text-destructive" : "text-muted-foreground"}`}>
                              {embedWarning ? "Anthropic does not provide embeddings. Choose OpenAI, OpenRouter, Ollama or LM Studio." : cap.hint}
                            </p>
                          </div>
                        );
                      })}
                    </div>
                  </Card>
                  <Callout>
                    Any OpenAI-compatible endpoint (vLLM, Groq, Together, Azure OpenAI…) works by choosing <strong>OpenAI</strong> and setting the base URL.
                    Use <strong>Test connection</strong> after editing to make a real call with the values above; leave the key blank to test with the stored key.
                  </Callout>
                  <details className="group rounded-xl border border-border bg-card">
                    <summary className="flex cursor-pointer items-center justify-between px-6 py-4 text-sm font-semibold text-card-foreground">
                      <span>
                        Equivalent <code className="rounded bg-secondary px-1 py-0.5 font-mono text-2xs">config.yaml</code>
                        <span className="ml-2 text-2xs font-normal text-muted-foreground">what saving will write; keys are referenced from .env, never stored in the UI</span>
                      </span>
                      <svg className="h-4 w-4 text-muted-foreground transition-transform group-open:rotate-180" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path strokeLinecap="round" strokeLinejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" /></svg>
                    </summary>
                    <pre className="overflow-x-auto border-t border-border px-6 py-4 font-mono text-2xs leading-relaxed text-foreground">
{`# Each stage of the pipeline can use a different provider and model.
# api_key / base_url on a capability override the provider-level block.
providers:
${CAPABILITIES.map((cap) => {
  const pf = form.providers[cap.id];
  const meta = PROVIDER_META[pf.provider];
  const lines = [
    `  ${cap.id}:${" ".repeat(Math.max(1, 12 - cap.id.length))}# ${cap.desc}`,
    `    provider: ${pf.provider}`,
    `    model: ${pf.model || "<model name>"}`,
  ];
  if (pf.base_url) lines.push(`    base_url: ${pf.base_url}`);
  if (meta?.needsKey) lines.push(`    api_key: \${${pf.provider.toUpperCase()}_API_KEY}${pf.has_key || pf.api_key ? "" : "   # not configured yet"}`);
  return lines.join("\n");
}).join("\n")}

# Provider-level credentials (shared by every capability on that provider)
${Array.from(new Set(CAPABILITIES.map((c) => form.providers[c.id].provider)))
  .map((pv) => {
    const meta = PROVIDER_META[pv];
    if (!meta) return `${pv}: {}`;
    return meta.needsKey
      ? `${pv}:\n  api_key: \${${pv.toUpperCase()}_API_KEY}`
      : `${pv}:\n  base_url: ${meta.defaultUrl}`;
  })
  .join("\n")}`}
                    </pre>
                  </details>
                </>
              )}

              {activeTab === "search" && (
                <>
                  <Card title="Fusion & reranking" description="How results from the retrievers are combined and re-scored.">
                    <NumberField label="RRF K (smoothing)" help="Higher values flatten the rank contribution; 60 is the standard default." value={form.search.rrf_k} min={1} max={200} onChange={(v) => update("search", { rrf_k: v })} />
                    <NumberField label="Max results per source" help="Caps hits from one source so a single wiki cannot crowd out others." value={form.search.max_results_per_source} min={1} max={20} onChange={(v) => update("search", { max_results_per_source: v })} />
                    <NumberField label="Context expansion (chunks)" help="Neighbouring chunks pulled in around each hit so answers see full paragraphs." value={form.search.context_expansion_chunks} min={0} max={10} onChange={(v) => update("search", { context_expansion_chunks: v })} />
                    <Toggle label="LLM reranking" description="Re-score the top hits with the Reranking model. Only runs when 5+ results are found." checked={form.search.rerank_enabled} onChange={(v) => update("search", { rerank_enabled: v })} />
                    {form.search.rerank_enabled && (
                      <div className="grid gap-4 sm:grid-cols-2">
                        <NumberField label="Rerank top N" stacked value={form.search.rerank_top_n} min={1} max={50} onChange={(v) => update("search", { rerank_top_n: v })} />
                        <NumberField label="Rerank timeout (s)" stacked help="Falls back to fusion order if the model is slower than this." value={form.search.rerank_timeout_s} min={0.5} max={60} step={0.5} onChange={(v) => update("search", { rerank_timeout_s: v })} />
                      </div>
                    )}
                  </Card>

                  <Card title="Answer context" description="How much evidence is expanded and how much of it is sent to the synthesis model. Trimming lowers cost and speeds up the first token; the UI always keeps the full source text.">
                    <NumberField label="Expand top N hits" help="Neighbouring chunks are only merged into this many top hits (one batched query). Lower is faster." value={form.search.context_expansion_top_n} min={0} max={50} onChange={(v) => update("search", { context_expansion_top_n: v })} />
                    <div className="grid gap-4 sm:grid-cols-2">
                      <NumberField label="Max chars per evidence item" stacked help={`≈ ${Math.round(form.search.synthesis_max_chars_per_item / 4)} tokens each`} value={form.search.synthesis_max_chars_per_item} min={200} max={20000} step={100} onChange={(v) => update("search", { synthesis_max_chars_per_item: v })} />
                      <NumberField label="Max chars total" stacked help={`≈ ${Math.round(form.search.synthesis_max_total_chars / 4)} tokens of evidence per answer`} value={form.search.synthesis_max_total_chars} min={1000} max={120000} step={500} onChange={(v) => update("search", { synthesis_max_total_chars: v })} />
                    </div>
                  </Card>

                  <Card title="Answer cache" description="Return a stored answer for a near-identical question instead of re-running search and synthesis. Opt in per project — cached answers are dropped the moment a project's source finishes a sync, so they never go stale.">
                    <Toggle label="Enable semantic answer cache" description="Off by default. Only first-turn questions whose every selected project is opted in are eligible." checked={form.search.answer_cache.enabled} onChange={(v) => update("search", { answer_cache: { ...form.search.answer_cache, enabled: v } })} />
                    {form.search.answer_cache.enabled && (
                      <>
                        <Field label="Match threshold" help={`Two questions count as the same above this cosine similarity. ${form.search.answer_cache.similarity_threshold.toFixed(2)} — higher is stricter.`} stacked>
                          <input
                            type="range" min={0.9} max={1} step={0.005}
                            value={form.search.answer_cache.similarity_threshold}
                            onChange={(e) => update("search", { answer_cache: { ...form.search.answer_cache, similarity_threshold: Number(e.target.value) } })}
                            className="w-full accent-[var(--primary)]"
                          />
                        </Field>
                        <div className="grid gap-4 sm:grid-cols-2">
                          <Field label="Time to live" stacked help="How long a cached answer can live before it expires.">
                            <select className="form-input" value={form.search.answer_cache.ttl_seconds} onChange={(e) => update("search", { answer_cache: { ...form.search.answer_cache, ttl_seconds: Number(e.target.value) } })}>
                              {[[300, "5 minutes"], [900, "15 minutes"], [1800, "30 minutes"], [3600, "1 hour"], [21600, "6 hours"], [86400, "1 day"]].map(([s, l]) => <option key={s} value={s}>{l}</option>)}
                            </select>
                          </Field>
                          <NumberField label="Max cached answers per scope" stacked help="Oldest answers are evicted beyond this count." value={form.search.answer_cache.max_entries_per_scope} min={1} max={512} onChange={(v) => update("search", { answer_cache: { ...form.search.answer_cache, max_entries_per_scope: v } })} />
                        </div>
                        <Field label="Opted-in projects" help="Only questions scoped to these projects are cached. Leave empty to keep the cache effectively off." stacked>
                          {projects.length === 0 ? (
                            <p className="text-2xs text-muted-foreground">No projects yet.</p>
                          ) : (
                            <div className="flex flex-wrap gap-2">
                              {projects.map((p) => {
                                const on = form.search.answer_cache.project_ids.includes(p.id);
                                return (
                                  <button
                                    key={p.id}
                                    type="button"
                                    onClick={() => update("search", { answer_cache: { ...form.search.answer_cache, project_ids: on ? form.search.answer_cache.project_ids.filter((x) => x !== p.id) : [...form.search.answer_cache.project_ids, p.id] } })}
                                    className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-2xs font-medium transition-colors ${on ? "border-primary bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground"}`}
                                  >
                                    {on && (
                                      <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}><path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" /></svg>
                                    )}
                                    {p.name}
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </Field>
                      </>
                    )}
                  </Card>

                  <Card title="Retriever weights" description="Relative importance of each strategy during fusion. Retrievers are only run when a matching source type exists in scope.">
                    <div className="grid gap-4 sm:grid-cols-2">
                      {RETRIEVERS.map((r) => (
                        <div key={r.id} className="rounded-lg border border-border/60 p-3">
                          <div className="mb-2 flex items-center justify-between">
                            <div>
                              <p className="text-2sm font-medium text-card-foreground">{r.label}</p>
                              <p className="text-2xs text-muted-foreground">{r.desc}</p>
                            </div>
                            <span className="font-mono text-2sm text-foreground">{form.search.retriever_weights[r.id].toFixed(1)}</span>
                          </div>
                          <input
                            type="range" min={0} max={3} step={0.1}
                            value={form.search.retriever_weights[r.id]}
                            onChange={(e) => update("search", { retriever_weights: { ...form.search.retriever_weights, [r.id]: Number(e.target.value) } })}
                            className="w-full accent-[var(--primary)]"
                          />
                        </div>
                      ))}
                    </div>
                  </Card>

                  <Card title="Freshness (age decay)" description="Half-life in days: a document loses half its score after this many days.">
                    <div className="grid gap-4 sm:grid-cols-2">
                      {[
                        ["slack_half_life_days", "Slack"],
                        ["wiki_half_life_days", "Wiki"],
                        ["code_half_life_days", "Code"],
                        ["custom_half_life_days", "Documents / URLs"],
                      ].map(([key, label]) => (
                        <NumberField key={key} label={`${label} (days)`} stacked value={form.search.age_decay[key]} min={7} max={3650} onChange={(v) => update("search", { age_decay: { ...form.search.age_decay, [key]: v } })} />
                      ))}
                    </div>
                  </Card>
                </>
              )}

              {activeTab === "auth" && (
                <>
                  <Card title="Status" description="How users currently authenticate.">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className={`rounded-md px-2.5 py-1 text-2xs font-medium ${form.auth.mode === "oidc" ? "bg-success/10 text-success" : "bg-primary/10 text-primary"}`}>
                        {form.auth.mode === "oidc" ? "Single sign-on (OIDC) + API keys" : "API keys only"}
                      </span>
                      <span className="text-2xs text-muted-foreground">
                        {form.auth.mode === "oidc" ? "Bearer tokens are validated against the issuer below." : "Configure an OIDC issuer to enable SSO for the web UI."}
                      </span>
                    </div>
                  </Card>

                  <Card title="Single sign-on (OIDC)" description="Connect your identity provider. Secrets are write-only.">
                    <Field label="Provider">
                      <select
                        className="form-input"
                        value={form.auth.oidc_provider}
                        onChange={(e) => {
                          const preset = OIDC_PRESETS[e.target.value];
                          update("auth", { oidc_provider: e.target.value, oidc_issuer: form.auth.oidc_issuer || preset?.issuer || "" });
                        }}
                      >
                        <option value="">Not configured</option>
                        {Object.entries(OIDC_PRESETS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                      </select>
                    </Field>
                    <Field label="Issuer URL" help="Discovery document is read from <issuer>/.well-known/openid-configuration.">
                      <input className="form-input font-mono" placeholder={OIDC_PRESETS[form.auth.oidc_provider]?.issuer || "https://issuer.example.com"} value={form.auth.oidc_issuer} onChange={(e) => update("auth", { oidc_issuer: e.target.value })} />
                    </Field>
                    <Field label="Audience" help={OIDC_PRESETS[form.auth.oidc_provider]?.audienceHint}>
                      <input className="form-input font-mono" value={form.auth.oidc_audience} onChange={(e) => update("auth", { oidc_audience: e.target.value })} />
                    </Field>
                    <Field label="JWKS URL" help="Leave blank to use the URL from the discovery document.">
                      <input className="form-input font-mono" value={form.auth.oidc_jwks_url} onChange={(e) => update("auth", { oidc_jwks_url: e.target.value })} />
                    </Field>
                    <Field label="Client ID">
                      <input className="form-input font-mono" value={form.auth.oidc_client_id} onChange={(e) => update("auth", { oidc_client_id: e.target.value })} />
                    </Field>
                    <Field label="Client secret">
                      <input className="form-input font-mono" type="password" autoComplete="off" placeholder={form.auth.has_client_secret ? "•••••••• configured (enter to replace)" : "client secret"} value={form.auth.oidc_client_secret} onChange={(e) => update("auth", { oidc_client_secret: e.target.value })} />
                    </Field>
                    <Field label="Default role" help="Assigned to users on their first SSO login.">
                      <select className="form-input" value={form.auth.default_role} onChange={(e) => update("auth", { default_role: e.target.value })}>
                        <option value="admin">Admin</option>
                        <option value="member">Member</option>
                        <option value="viewer">Viewer</option>
                      </select>
                    </Field>
                  </Card>

                  <Card title="API keys" description="Programmatic access for the CLI, MCP server and integrations.">
                    <Toggle label="Allow API key authentication" description="When off, users can no longer create new keys." checked={form.auth.allow_api_keys} onChange={(v) => update("auth", { allow_api_keys: v })} />
                    <Toggle label="Require project scope" description="New keys must be bound to a specific project." checked={form.auth.require_project_scope} onChange={(v) => update("auth", { require_project_scope: v })} />
                  </Card>

                  <Card title="Invitations" description="Defaults applied when admins invite people from Members & roles.">
                    <Field label="Invite link expiry (days)" help="How long a new or resent invite link stays valid. 1–365.">
                      <input
                        className="form-input"
                        type="number"
                        min={1}
                        max={365}
                        value={form.auth.invite_expiry_days}
                        onChange={(e) => update("auth", { invite_expiry_days: Number(e.target.value) })}
                      />
                    </Field>
                    <Field label="Allowed email domains" help="One per line. Leave blank to allow any domain. Invites to other domains are rejected.">
                      <textarea
                        className="form-input min-h-[80px] font-mono"
                        placeholder={"example.com\nacme.io"}
                        value={form.auth.invite_allowed_domains}
                        onChange={(e) => update("auth", { invite_allowed_domains: e.target.value })}
                      />
                    </Field>
                  </Card>
                </>
              )}

              {activeTab === "notifications" && (
                <>
                  <Card title="Sync notifications" description="Shown in the bell menu in the header. These preferences are yours only.">
                    <Toggle label="Sync failure alerts" description="A source's last sync attempt returned an error." checked={form.notifications.sync_failures ?? true} onChange={(v) => update("notifications", { sync_failures: v })} />
                    <Toggle label="Stale source warnings" description="A scheduled source hasn't synced in over 24 hours." checked={form.notifications.stale_sources ?? true} onChange={(v) => update("notifications", { stale_sources: v })} />
                    <Toggle label="New source notifications" description="A data source was added to the knowledge base." checked={form.notifications.new_sources ?? false} onChange={(v) => update("notifications", { new_sources: v })} />
                  </Card>
                  <Card title="Usage notifications" description="Account-level signals.">
                    <Toggle label="Rate limit warnings" description="You are approaching your query or token budget." checked={form.notifications.rate_limits ?? true} onChange={(v) => update("notifications", { rate_limits: v })} />
                    <Toggle label="Weekly usage report" description="A weekly summary of questions asked and sources used." checked={form.notifications.weekly_report ?? true} onChange={(v) => update("notifications", { weekly_report: v })} />
                  </Card>
                </>
              )}
            </fieldset>
          )}
        </div>
      </div>

      {/* Save bar */}
      {form && (
        <div className={`fixed inset-x-0 bottom-0 z-20 border-t border-border bg-background/95 backdrop-blur transition-transform lg:start-[280px] ${isDirty || savedAt ? "translate-y-0" : "translate-y-full"}`}>
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-3">
            <div className="text-2sm">
              {savedAt && !isDirty ? (
                <span className="flex items-center gap-1.5 text-success">
                  <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path strokeLinecap="round" strokeLinejoin="round" d="m4.5 12.75 6 6 9-13.5" /></svg>
                  Settings saved and applied
                </span>
              ) : saveError || validation[0] ? (
                <span className="text-destructive">{saveError || validation[0]}</span>
              ) : (
                <span className="text-muted-foreground">
                  Unsaved changes in {Array.from(dirtySections).map((s) => TABS.find((t) => t.sections.includes(s))?.label).filter((v, i, a) => a.indexOf(v) === i).join(", ")}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button onClick={handleReset} disabled={!isDirty || saving} className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary disabled:opacity-50">
                Discard
              </button>
              <button onClick={handleSave} disabled={!isDirty || saving || validation.length > 0} className="rounded-lg bg-primary px-5 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50">
                {saving ? "Saving…" : "Save changes"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Building blocks
// ---------------------------------------------------------------------------

function Card({ title, description, children }: { title: string; description: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card">
      <div className="border-b border-border px-6 py-4">
        <h2 className="text-sm font-semibold text-card-foreground">{title}</h2>
        <p className="mt-0.5 text-2xs text-muted-foreground">{description}</p>
      </div>
      <div className="space-y-5 px-6 py-5">{children}</div>
    </section>
  );
}

function Callout({ children }: { children: React.ReactNode }) {
  return <div className="rounded-lg border border-border/60 bg-card/60 px-4 py-3 text-2xs leading-relaxed text-muted-foreground">{children}</div>;
}

function Field({ label, help, stacked, children }: { label: string; help?: string; stacked?: boolean; children: React.ReactNode }) {
  if (stacked) {
    return (
      <div className="space-y-1.5">
        <label className="block text-2sm font-medium text-card-foreground">{label}</label>
        {children}
        {help && <p className="text-2xs text-muted-foreground">{help}</p>}
      </div>
    );
  }
  return (
    <div className="grid gap-1.5 sm:grid-cols-[220px_1fr] sm:items-start">
      <div className="sm:pt-2.5">
        <label className="text-2sm font-medium text-card-foreground">{label}</label>
      </div>
      <div className="space-y-1">
        {children}
        {help && <p className="text-2xs text-muted-foreground">{help}</p>}
      </div>
    </div>
  );
}

function Labeled({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="mb-1 block text-2xs font-medium text-muted-foreground">{label}</label>
      {children}
    </div>
  );
}

function NumberField({ label, help, value, min, max, step, stacked, onChange }: { label: string; help?: string; value: number; min?: number; max?: number; step?: number; stacked?: boolean; onChange: (v: number) => void }) {
  return (
    <Field label={label} help={help} stacked={stacked}>
      <input type="number" className="form-input sm:max-w-xs" value={value} min={min} max={max} step={step} onChange={(e) => onChange(Number(e.target.value))} />
    </Field>
  );
}

function Toggle({ label, description, checked, onChange }: { label: string; description: string; checked: boolean; onChange: (next: boolean) => void }) {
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
        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors focus:outline-none focus:ring-2 focus:ring-primary/40 disabled:cursor-not-allowed ${
          checked ? "bg-primary" : "bg-secondary"
        }`}
      >
        <span className={`pointer-events-none inline-block h-5 w-5 rounded-full bg-white shadow transition-transform ${checked ? "translate-x-5" : "translate-x-0"}`} />
      </button>
    </div>
  );
}
