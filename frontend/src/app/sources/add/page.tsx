"use client";

import { useState, useRef, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  fetchProjects,
  createSource,
  addSourceToProject,
  uploadFile,
  fetchUploads,
  reprocessUpload,
  testConnection,
  type Project,
  type SourceConfig,
  type Source,
  type TestConnectionResult,
} from "@/lib/api";
import { GovernanceFields } from "@/components/SourceGovernanceDialog";
import { useI18n } from "@/lib/i18n";
import { useCurrentUser } from "@/lib/useCurrentUser";

type SourceType = Source["type"];

// What a person actually connects. Each entry maps onto the backend's
// (type, provider / platform) triple, so the form never asks for those.
type Kind = "github" | "slack" | "confluence" | "jira" | "linear" | "gdrive" | "web" | "files" | "media";

const KINDS: Record<Kind, { type: SourceType; provider?: "url" | "google_drive" | "jira" | "linear"; platform?: "urls" | "confluence" }> = {
  github: { type: "code" },
  slack: { type: "slack" },
  confluence: { type: "wiki", platform: "confluence" },
  web: { type: "wiki", platform: "urls" },
  jira: { type: "custom", provider: "jira" },
  linear: { type: "custom", provider: "linear" },
  gdrive: { type: "custom", provider: "google_drive" },
  files: { type: "custom", provider: "url" },
  media: { type: "custom", provider: "url" },
};

const CATALOGUE: { titleKey: string; kinds: Kind[] }[] = [
  { titleKey: "srca.group.work", kinds: ["github", "slack", "jira", "linear"] },
  { titleKey: "srca.group.docs", kinds: ["confluence", "gdrive", "web"] },
  { titleKey: "srca.group.files", kinds: ["files", "media"] },
];

const DOCUMENT_ACCEPT = ".md,.txt,.pdf,.csv,.json,.html,.rst,.docx,.pptx,.xlsx,.jpg,.jpeg,.png,.tiff,.bmp,.webp";
const MEDIA_ACCEPT = "audio/*,video/*,.mp3,.wav,.m4a,.aac,.ogg,.opus,.flac,.mp4,.mov,.mkv,.webm,.avi,.m4v";

interface UploadItem {
  id: string;
  name: string;
  status: "ready" | "processing" | "error";
  error?: string | null;
  kind?: string;
  durationSeconds?: number | null;
}

function formatDuration(seconds?: number | null): string {
  if (!seconds) return "";
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}:${String(s).padStart(2, "0")}`;
}

export default function AddSourcePage() {
  const { t } = useI18n();
  const router = useRouter();
  const { canWrite } = useCurrentUser();

  const [name, setName] = useState("");
  const [governance, setGovernance] = useState({ classification: "internal", steward: "", purpose: "" });
  const [kind, setKind] = useState<Kind>("github");
  const [type, setType] = useState<SourceType>("code");
  const [schedule, setSchedule] = useState("Every 1 hour");
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // GitHub config
  const [ghRepo, setGhRepo] = useState("");
  const [ghToken, setGhToken] = useState("");

  // Slack config
  const [slackTokenType, setSlackTokenType] = useState<"bot" | "user">("bot");
  const [slackToken, setSlackToken] = useState("");
  const [slackChannels, setSlackChannels] = useState("");

  // Wiki config
  const [wikiPlatform, setWikiPlatform] = useState<"urls" | "confluence">("urls");
  const [wikiUrls, setWikiUrls] = useState("");
  const [confBaseUrl, setConfBaseUrl] = useState("");
  const [confEmail, setConfEmail] = useState("");
  const [confToken, setConfToken] = useState("");
  const [confSpaces, setConfSpaces] = useState("");

  // Custom config
  const [customProvider, setCustomProvider] = useState<"url" | "google_drive" | "jira" | "linear">("url");
  const [customUrls, setCustomUrls] = useState("");
  const [uploadedFiles, setUploadedFiles] = useState<UploadItem[]>([]);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Google Drive config
  const [gdriveServiceAccountJson, setGdriveServiceAccountJson] = useState("");
  const [gdriveFolderIds, setGdriveFolderIds] = useState("");

  // Jira config
  const [jiraBaseUrl, setJiraBaseUrl] = useState("");
  const [jiraEmail, setJiraEmail] = useState("");
  const [jiraToken, setJiraToken] = useState("");
  const [jiraProjects, setJiraProjects] = useState("");

  // Linear config
  const [linearApiKey, setLinearApiKey] = useState("");
  const [linearTeamIds, setLinearTeamIds] = useState("");

  // Test connection
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestConnectionResult | null>(null);

  useEffect(() => {
    fetchProjects().then(setProjects);
  }, []);

  const isUploadKind = kind === "files" || kind === "media";

  const selectKind = (next: Kind) => {
    const spec = KINDS[next];
    setKind(next);
    setType(spec.type);
    if (spec.provider) setCustomProvider(spec.provider);
    if (spec.platform) setWikiPlatform(spec.platform);
    setTestResult(null);
    setError(null);
  };

  const handleFileUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setUploadErrors([]);
    const added: UploadItem[] = [];
    const failed: string[] = [];
    for (const file of Array.from(files)) {
      try {
        const result = await uploadFile(file);
        added.push({ id: result.id, name: file.name, status: result.status ?? "ready", kind: result.kind });
      } catch (err) {
        // Say which file failed and why — a silent skip looks like success.
        failed.push(`${file.name}: ${err instanceof Error ? err.message : t("srcs.custom.uploadFailed")}`);
      }
    }
    setUploadedFiles((prev) => [...prev, ...added]);
    setUploadErrors(failed);
    setUploading(false);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  // Audio and video are transcribed in the background: poll until none is left processing.
  const anyProcessing = uploadedFiles.some((f) => f.status === "processing");
  useEffect(() => {
    if (!anyProcessing) return;
    const timer = setInterval(async () => {
      const all = await fetchUploads();
      const byId = new Map(all.map((u) => [u.id, u]));
      setUploadedFiles((prev) =>
        prev.map((f) => {
          const live = byId.get(f.id);
          return live
            ? { ...f, status: live.status ?? "ready", error: live.error, durationSeconds: live.duration_seconds }
            : f;
        }),
      );
    }, 3000);
    return () => clearInterval(timer);
  }, [anyProcessing]);

  const retryTranscription = async (id: string) => {
    try {
      await reprocessUpload(id);
      setUploadedFiles((prev) => prev.map((f) => (f.id === id ? { ...f, status: "processing", error: null } : f)));
    } catch (err) {
      setUploadErrors([err instanceof Error ? err.message : t("srcs.custom.uploadFailed")]);
    }
  };

  const buildConfig = (): SourceConfig => {
    if (type === "code") {
      const repos = ghRepo.split(",").map((r) => r.trim()).filter(Boolean);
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
    if (type === "wiki" && wikiPlatform === "confluence") {
      return {
        platform: "confluence",
        base_url: confBaseUrl.trim(),
        email: confEmail.trim(),
        api_token: confToken.trim(),
        space_keys: confSpaces.split(/[\s,]+/).map((k) => k.trim()).filter(Boolean),
      };
    }
    if (type === "wiki") {
      return { urls: wikiUrls.split("\n").map((u) => u.trim()).filter(Boolean) };
    }
    if (customProvider === "google_drive") {
      let parsed: Record<string, unknown> = {};
      try {
        parsed = gdriveServiceAccountJson.trim() ? JSON.parse(gdriveServiceAccountJson) : {};
      } catch {
        parsed = {};
      }
      return {
        provider: "google_drive",
        service_account_json: parsed,
        folder_ids: gdriveFolderIds.split(/[\s,]+/).map((f) => f.trim()).filter(Boolean),
      };
    }
    if (customProvider === "jira") {
      return {
        provider: "jira",
        base_url: jiraBaseUrl.trim(),
        email: jiraEmail.trim(),
        api_token: jiraToken.trim(),
        projects: jiraProjects.split(/[\s,]+/).map((p) => p.trim()).filter(Boolean),
      } as Record<string, unknown>;
    }
    if (customProvider === "linear") {
      return {
        provider: "linear",
        api_key: linearApiKey.trim(),
        team_ids: linearTeamIds.split(/[\s,]+/).map((t) => t.trim()).filter(Boolean),
      } as Record<string, unknown>;
    }
    const urls = customUrls.split("\n").map((u) => u.trim()).filter(Boolean);
    const config: SourceConfig = { provider: "url", urls };
    if (uploadedFiles.length > 0) {
      config.tags = { uploaded_file_ids: uploadedFiles.map((f) => f.id).join(",") };
    }
    return config;
  };

  const isValid = () => {
    // Uploaded files are indexed under their own names; nothing else to fill in.
    if (isUploadKind) return uploadedFiles.length > 0;
    if (!name.trim()) return false;
    if (type === "code" && !ghRepo.trim()) return false;
    if (type === "custom" && customProvider === "url" && !customUrls.trim() && uploadedFiles.length === 0) return false;
    if (type === "custom" && customProvider === "google_drive") {
      if (!gdriveServiceAccountJson.trim() || !gdriveFolderIds.trim()) return false;
      try {
        const parsed = JSON.parse(gdriveServiceAccountJson);
        if (!parsed.client_email || !parsed.private_key) return false;
      } catch {
        return false;
      }
    }
    if (type === "custom" && customProvider === "jira") {
      if (!jiraBaseUrl.trim() || !jiraEmail.trim() || !jiraToken.trim()) return false;
    }
    if (type === "custom" && customProvider === "linear") {
      if (!linearApiKey.trim()) return false;
    }
    if (type === "slack" && !slackToken.trim()) return false;
    if (type === "wiki" && wikiPlatform === "urls" && !wikiUrls.trim()) return false;
    if (type === "wiki" && wikiPlatform === "confluence") {
      // Email is optional: Data Center uses a personal access token alone.
      if (!confBaseUrl.trim() || !confToken.trim() || !confSpaces.trim()) return false;
    }
    return true;
  };

  const handleTestConnection = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const config = buildConfig();
      const result = await testConnection(type, config);
      setTestResult(result);
    } catch {
      setTestResult({ ok: false, error: t("srcs.test.unreachable") });
    }
    setTesting(false);
  };

  const handleSubmit = async () => {
    if (!isValid()) return;
    setSaving(true);
    setError(null);
    if (isUploadKind) {
      // Each uploaded file is already a source; just attach them to the project.
      if (selectedProjectId) {
        await Promise.allSettled(uploadedFiles.map((f) => addSourceToProject(selectedProjectId, f.id)));
      }
      router.push("/sources");
      return;
    }
    try {
      const newSource = await createSource({
        name: name.trim(),
        type,
        sync_schedule: schedule || undefined,
        config: buildConfig(),
        classification: governance.classification,
        steward_email: governance.steward.trim() || undefined,
        purpose: governance.purpose.trim() || undefined,
      });
      if (selectedProjectId) {
        try {
          await addSourceToProject(selectedProjectId, newSource.id);
        } catch {
          /* best-effort */
        }
      }
      router.push("/sources");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("srcs.err.create"));
      setSaving(false);
    }
  };

  if (!canWrite) {
    return (
      <div className="mx-auto max-w-3xl rounded-xl border border-border bg-card px-5 py-12 text-center">
        <p className="text-sm text-muted-foreground">{t("srca.readOnly")}</p>
        <button onClick={() => router.push("/sources")} className="mt-3 text-2sm font-medium text-primary hover:underline">
          {t("dash.panel.dataSources")}
        </button>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl">
      {/* Breadcrumb */}
      <nav className="mb-6 flex items-center gap-2 text-2sm text-muted-foreground">
        <button onClick={() => router.push("/sources")} className="hover:text-foreground transition-colors">
          {t("dash.panel.dataSources")}
        </button>
        <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
        </svg>
        <span className="text-foreground font-medium">{t("srca.title")}</span>
      </nav>

      {/* Page header */}
      <div className="mb-8">
        <h1 className="text-xl font-semibold tracking-tight text-foreground">{t("srca.title")}</h1>
        <p className="mt-1 text-2sm text-muted-foreground">{t("srca.subtitle")}</p>
      </div>

      {error && (
        <div className="mb-6 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-2sm text-destructive">
          {error}
        </div>
      )}

      <div className="space-y-8">
        {/* Section 2: Source Type */}
        <section className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-6 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("srca.sourceType")}</h2>
            <p className="mt-0.5 text-2xs text-muted-foreground">{t("srca.sourceTypeSub")}</p>
          </div>
          <div className="px-6 py-5">
            <div className="space-y-5">
              {CATALOGUE.map((group) => (
                <div key={group.titleKey}>
                  <p className="mb-2 text-2xs font-semibold uppercase tracking-wider text-muted-foreground">{t(group.titleKey)}</p>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    {group.kinds.map((k) => (
                      <TypeCard
                        key={k}
                        selected={kind === k}
                        onClick={() => selectKind(k)}
                        icon={<KindIcon kind={k} />}
                        title={t(`srca.kind.${k}`)}
                        desc={t(`srca.kind.${k}Desc`)}
                      />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Section 1: Basic Info */}
        <section className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-6 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("srca.basicInfo")}</h2>
            <p className="mt-0.5 text-2xs text-muted-foreground">{t("srca.basicInfoSub")}</p>
          </div>
          <div className="space-y-5 px-6 py-5">
            {!isUploadKind && <div>
              <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                {t("srcs.modal.nameLabel")}
                <span className="ml-1 text-destructive">*</span>
              </label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t("srcs.modal.namePlaceholder")}
                className="form-input"
              />
            </div>}
            {isUploadKind && projects.length === 0 && (
              <p className="text-2sm text-muted-foreground">{t("srca.uploadNamesNote")}</p>
            )}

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
                <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.modal.assignHint")}</p>
              </div>
            )}
          </div>
        </section>

        {/* Section 3: Connector Configuration */}
        <section className="rounded-xl border border-border bg-card">
          <div className="border-b border-border px-6 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">
              {type === "code" ? t("srcs.cfg.github") : type === "slack" ? t("srcs.cfg.slack") : type === "wiki" ? t("srcs.cfg.wiki") : t("srcs.cfg.content")}
            </h2>
            <p className="mt-0.5 text-2xs text-muted-foreground">{t("srca.configSub")}</p>
          </div>
          <div className="space-y-5 px-6 py-5">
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
                  <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.gh.repoHint")}</p>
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
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">{t("srcs.sl.tokenType")}</label>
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
                    {slackTokenType === "bot" ? t("srcs.sl.botHint") : t("srcs.sl.userHint")}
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
                  <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.sl.channelHint")}</p>
                </div>
              </>
            )}

            {type === "wiki" && (
              <>
                {wikiPlatform === "urls" && (
                  <div>
                    <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                      {t("srcs.wiki.urls")}
                      <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.onePerLine")}</span>
                    </label>
                    <textarea
                      value={wikiUrls}
                      onChange={(e) => setWikiUrls(e.target.value)}
                      placeholder={"https://wiki.example.com/space/page\nhttps://docs.example.com"}
                      rows={4}
                      className="form-input resize-y font-mono text-2xs"
                    />
                    <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.wiki.urlsHint")}</p>
                  </div>
                )}

                {wikiPlatform === "confluence" && (
                  <>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.conf.baseUrl")}<span className="ml-1 text-destructive">*</span>
                      </label>
                      <input
                        type="url"
                        value={confBaseUrl}
                        onChange={(e) => setConfBaseUrl(e.target.value)}
                        placeholder="https://acme.atlassian.net"
                        className="form-input font-mono text-2xs"
                      />
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.jira.email")}
                      </label>
                      <input
                        type="email"
                        value={confEmail}
                        onChange={(e) => setConfEmail(e.target.value)}
                        placeholder="you@acme.com"
                        className="form-input"
                      />
                      <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.conf.emailHint")}</p>
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.jira.token")}<span className="ml-1 text-destructive">*</span>
                      </label>
                      <input
                        type="password"
                        value={confToken}
                        onChange={(e) => setConfToken(e.target.value)}
                        autoComplete="off"
                        className="form-input font-mono text-2xs"
                      />
                      <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.jira.tokenHint")}</p>
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.conf.spaces")}<span className="ml-1 text-destructive">*</span>
                        <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.conf.spacesHint")}</span>
                      </label>
                      <input
                        type="text"
                        value={confSpaces}
                        onChange={(e) => setConfSpaces(e.target.value)}
                        placeholder="ENG, OPS"
                        className="form-input font-mono text-2xs"
                      />
                    </div>
                  </>
                )}
              </>
            )}

            {type === "custom" && (
              <>
                {customProvider === "google_drive" && (
                  <>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.gdrive.sa")}
                        <span className="ml-1 text-destructive">*</span>
                      </label>
                      <textarea
                        value={gdriveServiceAccountJson}
                        onChange={(e) => setGdriveServiceAccountJson(e.target.value)}
                        placeholder={'{\n  "type": "service_account",\n  "client_email": "...",\n  "private_key": "-----BEGIN PRIVATE KEY-----..."\n}'}
                        rows={6}
                        className="form-input resize-y font-mono text-2xs"
                      />
                      <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.gdrive.saHint")}</p>
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.gdrive.folders")}
                        <span className="ml-1 text-destructive">*</span>
                      </label>
                      <textarea
                        value={gdriveFolderIds}
                        onChange={(e) => setGdriveFolderIds(e.target.value)}
                        placeholder={"1AbC...xyZ\n1DeF...uvW"}
                        rows={3}
                        className="form-input resize-y font-mono text-2xs"
                      />
                      <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.gdrive.foldersHint")}</p>
                    </div>
                  </>
                )}

                {customProvider === "jira" && (
                  <>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.jira.baseUrl")}<span className="ml-1 text-destructive">*</span>
                      </label>
                      <input
                        type="url"
                        value={jiraBaseUrl}
                        onChange={(e) => setJiraBaseUrl(e.target.value)}
                        placeholder="https://acme.atlassian.net"
                        className="form-input"
                      />
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.jira.email")}<span className="ml-1 text-destructive">*</span>
                      </label>
                      <input
                        type="email"
                        value={jiraEmail}
                        onChange={(e) => setJiraEmail(e.target.value)}
                        placeholder="user@example.com"
                        className="form-input"
                      />
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.jira.token")}<span className="ml-1 text-destructive">*</span>
                      </label>
                      <input
                        type="password"
                        value={jiraToken}
                        onChange={(e) => setJiraToken(e.target.value)}
                        placeholder="ATATT3xFfGF0..."
                        className="form-input"
                      />
                      <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.jira.tokenHint")}</p>
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.jira.projects")}
                        <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.jira.projectsHint")}</span>
                      </label>
                      <input
                        type="text"
                        value={jiraProjects}
                        onChange={(e) => setJiraProjects(e.target.value)}
                        placeholder="ENG, OPS"
                        className="form-input"
                      />
                    </div>
                  </>
                )}

                {customProvider === "linear" && (
                  <>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.linear.apiKey")}<span className="ml-1 text-destructive">*</span>
                      </label>
                      <input
                        type="password"
                        value={linearApiKey}
                        onChange={(e) => setLinearApiKey(e.target.value)}
                        placeholder="lin_api_..."
                        className="form-input"
                      />
                      <p className="mt-1 text-2xs text-muted-foreground">{t("srcs.linear.apiKeyHint")}</p>
                    </div>
                    <div>
                      <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                        {t("srcs.linear.teams")}
                        <span className="ml-1 text-2xs text-muted-foreground">{t("srcs.linear.teamsHint")}</span>
                      </label>
                      <input
                        type="text"
                        value={linearTeamIds}
                        onChange={(e) => setLinearTeamIds(e.target.value)}
                        placeholder="team-uuid-1, team-uuid-2"
                        className="form-input"
                      />
                    </div>
                  </>
                )}

                {customProvider === "url" && <div>
                  <label className="mb-1.5 block text-2sm font-medium text-card-foreground">
                    {kind === "media" ? t("srca.media.upload") : t("srcs.custom.upload")}
                  </label>
                  <div
                    className={`relative flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-8 transition-colors ${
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
                      accept={kind === "media" ? MEDIA_ACCEPT : DOCUMENT_ACCEPT}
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
                        <svg className="mb-2 h-10 w-10 text-muted-foreground/30" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5m-13.5-9L12 3m0 0 4.5 4.5M12 3v13.5" />
                        </svg>
                        <p className="text-2sm text-muted-foreground">
                          {t("srcs.custom.dropPre")}<span className="font-medium text-primary">{t("srcs.custom.browse")}</span>
                        </p>
                        <p className="mt-1 text-2xs text-muted-foreground/60">
                          {kind === "media" ? t("srca.media.supports") : t("srca.files.supports")}
                        </p>
                      </>
                    )}
                  </div>
                  {kind === "media" && (
                    <p className="mt-2 text-2xs text-muted-foreground">{t("srca.media.note")}</p>
                  )}
                  {uploadErrors.length > 0 && (
                    <ul className="mt-3 space-y-1 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2">
                      {uploadErrors.map((msg) => (
                        <li key={msg} className="text-2xs text-destructive">{msg}</li>
                      ))}
                    </ul>
                  )}
                  {uploadedFiles.length > 0 && (
                    <ul className="mt-3 space-y-1.5">
                      {uploadedFiles.map((f) => (
                        <li key={f.id} className="rounded-lg bg-secondary/50 px-3 py-2">
                          <div className="flex items-center justify-between gap-3">
                            <span className="min-w-0 truncate text-2sm text-foreground">{f.name}</span>
                            <div className="flex shrink-0 items-center gap-2">
                              {f.status === "processing" && (
                                <span className="inline-flex items-center gap-1.5 text-2xs text-primary">
                                  <svg className="h-3.5 w-3.5 animate-spin" fill="none" viewBox="0 0 24 24">
                                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                                  </svg>
                                  {t("srca.upload.transcribing")}
                                </span>
                              )}
                              {f.status === "ready" && (
                                <span className="text-2xs text-emerald-600 dark:text-emerald-400">
                                  {t("srca.upload.ready")}{f.durationSeconds ? ` · ${formatDuration(f.durationSeconds)}` : ""}
                                </span>
                              )}
                              {f.status === "error" && (
                                <button type="button" onClick={(e) => { e.stopPropagation(); retryTranscription(f.id); }} className="text-2xs font-medium text-destructive underline">
                                  {t("srca.upload.retry")}
                                </button>
                              )}
                              <button
                                type="button"
                                aria-label={t("common.remove")}
                                onClick={(e) => { e.stopPropagation(); setUploadedFiles((prev) => prev.filter((x) => x.id !== f.id)); }}
                                className="text-muted-foreground hover:text-destructive"
                              >
                                <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18 18 6M6 6l12 12" />
                                </svg>
                              </button>
                            </div>
                          </div>
                          {f.status === "error" && f.error && <p className="mt-1 text-2xs text-destructive">{f.error}</p>}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>}
              </>
            )}

            {/* Test connection */}
            <div className={`${isUploadKind ? "hidden" : "flex"} items-center gap-3 border-t border-border pt-5`}>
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
              {testResult && (
                <span className={`text-2sm font-medium ${testResult.ok ? "text-emerald-600 dark:text-emerald-400" : "text-destructive"}`}>
                  {testResult.ok
                    ? t("srcs.test.ok")
                    : testResult.checks && testResult.checks.length > 0
                      ? t("srcs.test.fail")
                      : testResult.error || t("srcs.test.fail")}
                </span>
              )}
            </div>

            {testResult && testResult.checks && testResult.checks.length > 0 && (
              <ul className="space-y-2 rounded-lg border border-border bg-muted/30 px-4 py-3">
                {testResult.checks.map((check) => (
                  <li key={check.name} className="flex items-start gap-2 text-2sm">
                    <span
                      aria-hidden
                      className={`mt-1.5 inline-block h-2 w-2 shrink-0 rounded-full ${check.ok ? "bg-emerald-500" : "bg-red-500"}`}
                    />
                    <div className="min-w-0">
                      <p className="text-card-foreground">
                        <span className="font-medium">{check.name}</span>
                        {check.detail && <span className="ml-2 text-2xs text-muted-foreground">{check.detail}</span>}
                      </p>
                      {!check.ok && check.hint && (
                        <p className="mt-0.5 text-2xs text-destructive">{check.hint}</p>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}

            {testResult && testResult.ok && testResult.message && (
              <p className="text-2xs text-muted-foreground">{testResult.message}</p>
            )}

            {testResult && !testResult.ok && testResult.error && !(testResult.checks && testResult.checks.length > 0) && (
              <div className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-2sm text-red-800 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300">
                {testResult.error}
              </div>
            )}

            {testResult && testResult.ok && !(testResult.checks && testResult.checks.length > 0) && (testResult.team || testResult.repos || testResult.channels) && (
              <div className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-2sm text-emerald-800 dark:border-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-300">
                {testResult.team && <p className="text-2xs">{t("srcs.test.workspace", { team: testResult.team, bot: testResult.bot_user ?? "" })}</p>}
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
          </div>
        </section>

        {/* Governance: who answers for this content, and how sensitive it is */}
        <section className={`rounded-xl border border-border bg-card ${isUploadKind ? "hidden" : ""}`}>
          <div className="border-b border-border px-6 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("gov.section")}</h2>
            <p className="mt-0.5 text-2xs text-muted-foreground">{t("gov.sectionSub")}</p>
          </div>
          <div className="px-6 py-5"><GovernanceFields value={governance} onChange={setGovernance} /></div>
        </section>

        {/* Section 4: Sync Schedule */}
        <section className={`rounded-xl border border-border bg-card ${isUploadKind ? "hidden" : ""}`}>
          <div className="border-b border-border px-6 py-4">
            <h2 className="text-sm font-semibold text-card-foreground">{t("srca.schedule")}</h2>
            <p className="mt-0.5 text-2xs text-muted-foreground">{t("srca.scheduleSub")}</p>
          </div>
          <div className="px-6 py-5">
            <select value={schedule} onChange={(e) => setSchedule(e.target.value)} className="form-input">
              <option value="Every 15 min">{t("srcs.sched.m15")}</option>
              <option value="Every 30 min">{t("srcs.sched.m30")}</option>
              <option value="Every 1 hour">{t("srcs.sched.h1")}</option>
              <option value="Every 6 hours">{t("srcs.sched.h6")}</option>
              <option value="Every 24 hours">{t("srcs.sched.daily")}</option>
              <option value="Manual">{t("srcs.sched.manual")}</option>
            </select>
            <p className="mt-2 text-2xs text-muted-foreground">{t("srcs.sched.hint")}</p>
          </div>
        </section>

        {/* Footer actions */}
        <div className="flex items-center justify-between pb-8">
          <button
            onClick={() => router.push("/sources")}
            className="rounded-lg border border-border px-5 py-2.5 text-2sm font-medium text-foreground hover:bg-secondary"
          >
            {t("common.cancel")}
          </button>
          <button
            onClick={handleSubmit}
            disabled={!isValid() || saving}
            className="inline-flex items-center gap-2 rounded-lg bg-primary px-5 py-2.5 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            {saving && (
              <svg className="h-4 w-4 animate-spin" fill="none" viewBox="0 0 24 24">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
              </svg>
            )}
            {isUploadKind ? t("srca.upload.done") : t("srcs.createSource")}
          </button>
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

function KindIcon({ kind }: { kind: Kind }) {
  if (kind === "github") return <GitHubIcon />;
  if (kind === "slack") return <SlackIcon />;
  if (kind === "confluence" || kind === "web") return <WikiIcon />;
  const paths: Record<string, string> = {
    // ticket
    jira: "M16.5 6v.75m0 3v.75m0 3v.75m0 3V18m-9-5.25h5.25M7.5 15h3M3.375 5.25c-.621 0-1.125.504-1.125 1.125v3.026a2.999 2.999 0 0 1 0 5.198v3.026c0 .621.504 1.125 1.125 1.125h17.25c.621 0 1.125-.504 1.125-1.125v-3.026a2.999 2.999 0 0 1 0-5.198V6.375c0-.621-.504-1.125-1.125-1.125H3.375Z",
    linear: "M9 12.75 11.25 15 15 9.75M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
    // folder
    gdrive: "M2.25 12.75V12A2.25 2.25 0 0 1 4.5 9.75h15A2.25 2.25 0 0 1 21.75 12v.75m-8.69-6.44-2.12-2.12a1.5 1.5 0 0 0-1.061-.44H4.5A2.25 2.25 0 0 0 2.25 6v12a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9a2.25 2.25 0 0 0-2.25-2.25h-5.379a1.5 1.5 0 0 1-1.06-.44Z",
    // document
    files: "M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z",
    // play
    media: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z M15.91 11.672a.375.375 0 0 1 0 .656l-5.603 3.113a.375.375 0 0 1-.557-.328V8.887c0-.286.307-.466.557-.327l5.603 3.112Z",
  };
  return (
    <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d={paths[kind] ?? paths.files} />
    </svg>
  );
}

function GitHubIcon() {
  return (
    <svg className="h-6 w-6" viewBox="0 0 24 24" fill="currentColor">
      <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z" />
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

function CustomIcon() {
  return (
    <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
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
