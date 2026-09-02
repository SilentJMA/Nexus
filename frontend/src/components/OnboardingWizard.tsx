"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { createProject, createSource, syncSource } from "@/lib/api";

type Step = "welcome" | "project" | "source" | "sync" | "done";

export default function OnboardingWizard({ onComplete }: { onComplete: () => void }) {
  const router = useRouter();
  const [step, setStep] = useState<Step>("welcome");
  const [projectName, setProjectName] = useState("");
  const [projectDesc, setProjectDesc] = useState("");
  const [createdProjectId, setCreatedProjectId] = useState("");
  const [sourceType, setSourceType] = useState<"code" | "slack" | "wiki" | "custom">("code");
  const [sourceName, setSourceName] = useState("");
  const [createdSourceId, setCreatedSourceId] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function handleCreateProject() {
    if (!projectName.trim()) return;
    setSaving(true);
    setError("");
    try {
      const project = await createProject({ name: projectName, description: projectDesc });
      setCreatedProjectId(project.id);
      setStep("source");
    } catch (e: any) {
      setError(e.message || "Failed to create project");
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateSource() {
    if (!sourceName.trim()) return;
    setSaving(true);
    setError("");
    try {
      const source = await createSource({ name: sourceName, type: sourceType, config: {} });
      setCreatedSourceId(source.id);
      setStep("sync");
    } catch (e: any) {
      setError(e.message || "Failed to create source");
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
      setError(e.message || "Sync failed — you can configure and sync later");
      setStep("done");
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
            <h2 className="text-lg font-semibold text-card-foreground">Welcome to Nexus</h2>
            <p className="text-2sm text-muted-foreground">
              Let&apos;s set up your knowledge base in a few quick steps. You&apos;ll create a project, connect a data source, and run your first sync.
            </p>
            <div className="flex justify-center gap-3 pt-2">
              <button onClick={handleSkip} className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-muted-foreground hover:text-foreground">
                Skip for now
              </button>
              <button onClick={() => setStep("project")} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-white hover:bg-primary/90">
                Get started
              </button>
            </div>
          </div>
        )}

        {step === "project" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold text-card-foreground">Create your first project</h2>
              <p className="mt-1 text-2sm text-muted-foreground">Projects group data sources and scope your searches.</p>
            </div>
            <StepIndicator current={1} />
            <div className="space-y-3">
              <div>
                <label className="mb-1 block text-2sm font-medium text-card-foreground">Project Name</label>
                <input
                  type="text"
                  value={projectName}
                  onChange={(e) => setProjectName(e.target.value)}
                  placeholder="e.g., Backend API, Mobile App"
                  className="form-input w-full"
                />
              </div>
              <div>
                <label className="mb-1 block text-2sm font-medium text-card-foreground">Description (optional)</label>
                <input
                  type="text"
                  value={projectDesc}
                  onChange={(e) => setProjectDesc(e.target.value)}
                  placeholder="What this project covers"
                  className="form-input w-full"
                />
              </div>
            </div>
            {error && <p className="text-2sm text-destructive">{error}</p>}
            <div className="flex justify-between pt-2">
              <button onClick={handleSkip} className="text-2sm font-medium text-muted-foreground hover:text-foreground">
                Skip setup
              </button>
              <button
                onClick={handleCreateProject}
                disabled={!projectName.trim() || saving}
                className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-white hover:bg-primary/90 disabled:opacity-50"
              >
                {saving ? "Creating..." : "Next: Connect a source"}
              </button>
            </div>
          </div>
        )}

        {step === "source" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold text-card-foreground">Connect a data source</h2>
              <p className="mt-1 text-2sm text-muted-foreground">Choose what to index first. You can add more later.</p>
            </div>
            <StepIndicator current={2} />
            <div className="grid grid-cols-2 gap-3">
              {(["code", "slack", "wiki", "custom"] as const).map((t) => (
                <button
                  key={t}
                  onClick={() => setSourceType(t)}
                  className={`rounded-lg border p-3 text-start transition-colors ${
                    sourceType === t
                      ? "border-primary bg-primary/5"
                      : "border-border hover:border-primary/50"
                  }`}
                >
                  <span className="block text-2sm font-medium text-card-foreground capitalize">{t === "code" ? "GitHub" : t}</span>
                  <span className="block text-2xs text-muted-foreground">
                    {t === "code" && "Index code repos"}
                    {t === "slack" && "Ingest Slack channels"}
                    {t === "wiki" && "Documentation & wikis"}
                    {t === "custom" && "URLs or files"}
                  </span>
                </button>
              ))}
            </div>
            <div>
              <label className="mb-1 block text-2sm font-medium text-card-foreground">Source Name</label>
              <input
                type="text"
                value={sourceName}
                onChange={(e) => setSourceName(e.target.value)}
                placeholder="e.g., Main Repo, #engineering"
                className="form-input w-full"
              />
            </div>
            {error && <p className="text-2sm text-destructive">{error}</p>}
            <div className="flex justify-between pt-2">
              <button onClick={() => setStep("project")} className="text-2sm font-medium text-muted-foreground hover:text-foreground">
                Back
              </button>
              <button
                onClick={handleCreateSource}
                disabled={!sourceName.trim() || saving}
                className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-white hover:bg-primary/90 disabled:opacity-50"
              >
                {saving ? "Creating..." : "Next: Run sync"}
              </button>
            </div>
          </div>
        )}

        {step === "sync" && (
          <div className="space-y-4">
            <div>
              <h2 className="text-lg font-semibold text-card-foreground">Run your first sync</h2>
              <p className="mt-1 text-2sm text-muted-foreground">
                Start indexing your data source. You can configure detailed settings from the Sources page later.
              </p>
            </div>
            <StepIndicator current={3} />
            <div className="rounded-lg border border-border bg-muted/30 p-4">
              <p className="text-2sm text-card-foreground">
                <span className="font-medium">Source:</span> {sourceName}
              </p>
              <p className="text-2sm text-muted-foreground">
                <span className="font-medium">Type:</span> {sourceType === "code" ? "GitHub" : sourceType}
              </p>
            </div>
            {error && <p className="text-2sm text-destructive">{error}</p>}
            <div className="flex justify-between pt-2">
              <button onClick={() => { setStep("done"); handleFinish(); }} className="text-2sm font-medium text-muted-foreground hover:text-foreground">
                Skip sync
              </button>
              <button
                onClick={handleSync}
                disabled={saving}
                className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-white hover:bg-primary/90 disabled:opacity-50"
              >
                {saving ? "Starting sync..." : "Start sync"}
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
            <h2 className="text-lg font-semibold text-card-foreground">You&apos;re all set!</h2>
            <p className="text-2sm text-muted-foreground">
              Your knowledge base is ready. Head to the dashboard or start asking questions.
            </p>
            <div className="flex justify-center gap-3 pt-2">
              <button onClick={handleFinish} className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-white hover:bg-primary/90">
                Go to Dashboard
              </button>
            </div>
          </div>
        )}
      </div>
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
                  ? "bg-primary text-white"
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
