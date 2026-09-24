"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  addSourceToProject,
  createProject,
  createSource,
  fetchProviderStatus,
  syncSource,
  type ProviderStatus,
  type SourceConfig,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Step = "welcome" | "project" | "source" | "sync" | "done";

export default function OnboardingWizard({ onComplete }: { onComplete: () => void }) {
  const { t } = useI18n();
  const router = useRouter();
  const [step, setStep] = useState<Step>("welcome");
  const [projectName, setProjectName] = useState("");
  const [projectDesc, setProjectDesc] = useState("");
  const [createdProjectId, setCreatedProjectId] = useState("");
  const [sourceType, setSourceType] = useState<"code" | "slack" | "wiki" | "custom">("code");
  const [sourceName, setSourceName] = useState("");
  const [createdSourceId, setCreatedSourceId] = useState("");
  // Connection details, one set per source type (the full form at /sources/add has more options).
  const [repos, setRepos] = useState("");
  const [token, setToken] = useState("");
  const [channels, setChannels] = useState("");
  const [urls, setUrls] = useState("");
  const [providerStatus, setProviderStatus] = useState<ProviderStatus | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // Syncing needs an embed model (and distill for Slack); check before offering the sync.
  useEffect(() => {
    if (step === "sync") fetchProviderStatus().then(setProviderStatus);
  }, [step]);

  const syncBlockers = providerStatus
    ? ["embed", ...(sourceType === "slack" ? ["distill"] : [])]
        .map((c) => providerStatus.problems[c])
        .filter(Boolean)
    : [];

  const splitList = (v: string) => v.split(/[\n,]+/).map((x) => x.trim()).filter(Boolean);

  function buildConfig(): SourceConfig {
    if (sourceType === "code") {
      const config: SourceConfig = { repos: splitList(repos) };
      if (token.trim()) config.token = token.trim();
      return config;
    }
    if (sourceType === "slack") return { bot_token: token.trim(), channels: splitList(channels) };
    if (sourceType === "wiki") return { urls: splitList(urls) };
    return { provider: "url", urls: splitList(urls) };
  }

  function sourceIsValid() {
    if (!sourceName.trim()) return false;
    if (sourceType === "code") return splitList(repos).length > 0;
    if (sourceType === "slack") return token.trim() !== "" && splitList(channels).length > 0;
    return splitList(urls).length > 0;
  }

  async function handleCreateProject() {
    if (!projectName.trim()) return;
    setSaving(true);
    setError("");
    try {
      const project = await createProject({ name: projectName, description: projectDesc });
      setCreatedProjectId(project.id);
      setStep("source");
    } catch (e: any) {
      setError(e.message || t("projp.err.create"));
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateSource() {
    if (!sourceIsValid()) return;
    setSaving(true);
    setError("");
    try {
      const source = await createSource({ name: sourceName.trim(), type: sourceType, config: buildConfig() });
      setCreatedSourceId(source.id);
      if (createdProjectId) {
        try {
          await addSourceToProject(createdProjectId, source.id);
        } catch {
          /* best-effort: the source still exists and can be linked from Projects */
        }
      }
      setStep("sync");
    } catch (e: any) {
      setError(e.message || t("srcs.err.create"));
    } finally {
      setSaving(false);
    }
  }

  async function handleSync() {
    setSaving(true);
    setError("");
    try {
      await syncSource(createdSourceId);
      setStep("done");
    } catch (e: any) {
      // Stay on this step so the reason (e.g. providers not set up) is visible.
      setError(e.message || t("onb.errSync"));
    } finally {
      setSaving(false);
    }
  }

  function handleFinish() {
    try {
      localStorage.setItem("nexus-onboarding-complete", "true");
    } catch {}
    onComplete();
  }

  function handleSkip() {
    try {
      localStorage.setItem("nexus-onboarding-complete", "true");
    } catch {}
    onComplete();
  }

  function leaveTo(path: string) {
    handleFinish();
    router.push(path);
  }

  return (
    <div className="mx-auto max-w-lg space-y-6">
      <div className="rounded-xl border border-border bg-card p-8">
        {step === "welcome" && (
          <div className="space-y-4 text-center">
            <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-primary/10">
              <svg className="h-8 w-8 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 21v-8.25M15.75 21v-8.25M8.25 21v-8.25M3 9l9-6 9 6m-1.5 12V10.332A48.36 48.36 0 0 0 12 9.75c-2.551 0-5.056.2-7.5.582V21" />
              </svg>
            </div>
            <h2 className="text-lg font-semibold text-card-foreground">{t("onb.welcomeTitle")}</h2>
            <p className="text-2sm text-muted-foreground">{t("onb.welcomeBody")}</p>
            <div className="flex justify-center gap-3 pt-2">
              <button onClick={handleSkip} className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-muted-foreground hover:text-foreground">
                {t("onb.skipNow")}
              </button>
              <button onClick={() => setStep("project")} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90">
                {t("onb.getStarted")}
              </button>
            </div>
          </div>
        )}

        {step === "project" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold text-card-foreground">{t("onb.projectTitle")}</h2>
              <p className="mt-1 text-2sm text-muted-foreground">{t("onb.projectSub")}</p>
            </div>
            <StepIndicator current={1} />
            <div className="space-y-3">
              <div>
                <label className="mb-1 block text-2sm font-medium text-card-foreground">{t("onb.projectName")}</label>
                <input
                  type="text"
                  value={projectName}
                  onChange={(e) => setProjectName(e.target.value)}
                  placeholder={t("onb.projectNamePlaceholder")}
                  className="form-input w-full"
                />
              </div>
              <div>
                <label className="mb-1 block text-2sm font-medium text-card-foreground">{t("onb.descOptional")}</label>
                <input
                  type="text"
                  value={projectDesc}
                  onChange={(e) => setProjectDesc(e.target.value)}
                  placeholder={t("onb.descPlaceholder")}
                  className="form-input w-full"
                />
              </div>
            </div>
            {error && <p className="text-2sm text-destructive">{error}</p>}
            <div className="flex justify-between pt-2">
              <button onClick={handleSkip} className="text-2sm font-medium text-muted-foreground hover:text-foreground">
                {t("onb.skipSetup")}
              </button>
              <button
                onClick={handleCreateProject}
                disabled={!projectName.trim() || saving}
                className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
              >
                {saving ? t("onb.creating") : t("onb.nextSource")}
              </button>
            </div>
          </div>
        )}

        {step === "source" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold text-card-foreground">{t("onb.sourceTitle")}</h2>
              <p className="mt-1 text-2sm text-muted-foreground">{t("onb.sourceSub")}</p>
            </div>
            <StepIndicator current={2} />
            <div className="grid grid-cols-2 gap-3">
              {(["code", "slack", "wiki", "custom"] as const).map((st) => (
                <button
                  key={st}
                  onClick={() => setSourceType(st)}
                  className={`rounded-lg border p-3 text-start transition-colors ${
                    sourceType === st
                      ? "border-primary bg-primary/5"
                      : "border-border hover:border-primary/50"
                  }`}
                >
                  <span className="block text-2sm font-medium text-card-foreground">{t("onb.label." + st)}</span>
                  <span className="block text-2xs text-muted-foreground">{t("onb.type." + st)}</span>
                </button>
              ))}
            </div>
            <div>
              <label className="mb-1 block text-2sm font-medium text-card-foreground">{t("onb.sourceName")}</label>
              <input
                type="text"
                value={sourceName}
                onChange={(e) => setSourceName(e.target.value)}
                placeholder={t("onb.sourceNamePlaceholder")}
                className="form-input w-full"
              />
            </div>

            {sourceType === "code" && (
              <>
                <Field label={t("srcs.gh.repo")} hint={t("srcs.gh.repoHint")}>
                  <input type="text" value={repos} onChange={(e) => setRepos(e.target.value)} placeholder={t("srcs.gh.repoPlaceholder")} className="form-input w-full" />
                </Field>
                <Field label={t("srcs.gh.token")} note={t("srcs.gh.tokenOptional")}>
                  <input type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" className="form-input w-full" />
                </Field>
              </>
            )}
            {sourceType === "slack" && (
              <>
                <Field label={t("srcs.sl.botToken")}>
                  <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="xoxb-..." autoComplete="off" className="form-input w-full" />
                </Field>
                <Field label={t("srcs.sl.channels")} note={t("srcs.sl.commaSep")} hint={t("srcs.sl.channelHint")}>
                  <input type="text" value={channels} onChange={(e) => setChannels(e.target.value)} placeholder="C0123456789" className="form-input w-full" />
                </Field>
              </>
            )}
            {(sourceType === "wiki" || sourceType === "custom") && (
              <Field label={t(sourceType === "wiki" ? "srcs.wiki.urls" : "srcs.custom.urls")} note={t("srcs.onePerLine")}>
                <textarea
                  value={urls}
                  onChange={(e) => setUrls(e.target.value)}
                  rows={3}
                  placeholder={"https://docs.example.com/guide\nhttps://example.com/faq"}
                  className="form-input w-full font-mono text-2sm"
                />
              </Field>
            )}

            <p className="text-2xs text-muted-foreground">
              {t("onb.moreOptions")}{" "}
              <button onClick={() => leaveTo("/sources/add")} className="font-medium text-primary hover:underline">
                {t("onb.openFullForm")}
              </button>
            </p>

            {error && <p className="text-2sm text-destructive">{error}</p>}
            <div className="flex items-center justify-between pt-2">
              <button onClick={() => setStep("project")} className="text-2sm font-medium text-muted-foreground hover:text-foreground">
                {t("common.back")}
              </button>
              <div className="flex items-center gap-3">
                <button onClick={() => setStep("done")} className="text-2sm font-medium text-muted-foreground hover:text-foreground">
                  {t("onb.skipStep")}
                </button>
                <button
                  onClick={handleCreateSource}
                  disabled={!sourceIsValid() || saving}
                  className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                >
                  {saving ? t("onb.creating") : t("onb.nextSync")}
                </button>
              </div>
            </div>
          </div>
        )}

        {step === "sync" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold text-card-foreground">{t("onb.syncTitle")}</h2>
              <p className="mt-1 text-2sm text-muted-foreground">{t("onb.syncSub")}</p>
            </div>
            <StepIndicator current={3} />
            <div className="rounded-lg border border-border bg-muted/30 p-4">
              <p className="text-2sm text-card-foreground">
                <span className="font-medium">{t("onb.sourceColon")}</span> {sourceName}
              </p>
              <p className="text-2sm text-muted-foreground">
                <span className="font-medium">{t("onb.typeColon")}</span> {t("onb.label." + sourceType)}
              </p>
            </div>
            {syncBlockers.length > 0 && (
              <div className="space-y-2 rounded-lg border border-warning/40 bg-warning/10 p-4">
                <p className="text-2sm font-medium text-foreground">{t("onb.providersTitle")}</p>
                <p className="text-2xs text-muted-foreground">{t("onb.providersBody")}</p>
                <ul className="list-disc ps-5 text-2xs text-muted-foreground">
                  {syncBlockers.map((p) => <li key={p}>{p}</li>)}
                </ul>
                <button
                  onClick={() => leaveTo("/settings?tab=providers")}
                  className="rounded-lg bg-primary px-3 py-1.5 text-2xs font-medium text-primary-foreground hover:bg-primary/90"
                >
                  {t("prov.configure")}
                </button>
              </div>
            )}
            {error && <p className="text-2sm text-destructive">{error}</p>}
            <div className="flex justify-between pt-2">
              <button onClick={() => { setStep("done"); handleFinish(); }} className="text-2sm font-medium text-muted-foreground hover:text-foreground">
                {t("onb.skipSync")}
              </button>
              <button
                onClick={handleSync}
                disabled={saving || !providerStatus || syncBlockers.length > 0}
                className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
              >
                {saving ? t("onb.startingSync") : t("onb.startSync")}
              </button>
            </div>
          </div>
        )}

        {step === "done" && (
          <div className="space-y-4 text-center">
            <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-success/10">
              <svg className="h-8 w-8 text-success" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 12.75l6 6 9-13.5" />
              </svg>
            </div>
            <h2 className="text-lg font-semibold text-card-foreground">{t("onb.doneTitle")}</h2>
            <p className="text-2sm text-muted-foreground">{t("onb.doneBody")}</p>
            <div className="flex justify-center gap-3 pt-2">
              <button onClick={handleFinish} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:bg-primary/90">
                {t("onb.goDashboard")}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function Field({ label, note, hint, children }: { label: string; note?: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="mb-1 block text-2sm font-medium text-card-foreground">
        {label}
        {note && <span className="ms-1 text-2xs font-normal text-muted-foreground">{note}</span>}
      </label>
      {children}
      {hint && <p className="mt-1 text-2xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function StepIndicator({ current }: { current: number }) {
  return (
    <div className="flex items-center gap-2">
      {[1, 2, 3].map((s) => (
        <div key={s} className="flex items-center gap-2">
          <div
            className={`flex h-6 w-6 items-center justify-center rounded-full text-2xs font-medium ${
              s < current
                ? "bg-success text-white"
                : s === current
                  ? "bg-primary text-primary-foreground"
                  : "bg-muted text-muted-foreground"
            }`}
          >
            {s < current ? (
              <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 12.75l6 6 9-13.5" />
              </svg>
            ) : (
              s
            )}
          </div>
          {s < 3 && <div className={`h-0.5 w-8 ${s < current ? "bg-success" : "bg-muted"}`} />}
        </div>
      ))}
    </div>
  );
}
