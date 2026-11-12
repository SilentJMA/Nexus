"use client";

import { useState } from "react";
import { approveSource, reconcileSource, updateSource, type ReconcileResult, type Source } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export const CLASSIFICATIONS = ["public", "internal", "confidential", "restricted"] as const;

/** Label with a shape as well as a colour, so the level reads without colour. */
export function ClassificationBadge({ level }: { level?: string }) {
  const { t } = useI18n();
  const value = level || "internal";
  const tone =
    value === "restricted" ? "border-destructive/40 bg-destructive/10 text-destructive"
    : value === "confidential" ? "border-warning/50 bg-warning/10 text-warning"
    : "border-border bg-muted text-muted-foreground";
  const marks = { public: "○", internal: "◐", confidential: "◕", restricted: "●" } as Record<string, string>;
  return (
    <span className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-2xs font-medium ${tone}`}>
      <span aria-hidden>{marks[value] ?? "●"}</span>
      {t(`gov.class.${value}`)}
    </span>
  );
}

export function GovernanceFields({
  value, onChange,
}: {
  value: { classification: string; steward: string; purpose: string };
  onChange: (next: { classification: string; steward: string; purpose: string }) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <label className="block">
        <span className="mb-1 block text-2sm font-medium text-card-foreground">{t("gov.classification")}</span>
        <select className="form-input" value={value.classification} onChange={(e) => onChange({ ...value, classification: e.target.value })}>
          {CLASSIFICATIONS.map((c) => <option key={c} value={c}>{t(`gov.class.${c}`)}</option>)}
        </select>
      </label>
      <label className="block">
        <span className="mb-1 block text-2sm font-medium text-card-foreground">{t("gov.steward")}</span>
        <input type="email" className="form-input" value={value.steward} placeholder="name@example.com" onChange={(e) => onChange({ ...value, steward: e.target.value })} />
        <span className="mt-1 block text-2xs text-muted-foreground">{t("gov.stewardHint")}</span>
      </label>
      <label className="block sm:col-span-2">
        <span className="mb-1 block text-2sm font-medium text-card-foreground">{t("gov.purpose")}</span>
        <textarea className="form-input" rows={2} maxLength={500} value={value.purpose} placeholder={t("gov.purposePlaceholder")} onChange={(e) => onChange({ ...value, purpose: e.target.value })} />
      </label>
    </div>
  );
}

/** When the index was last compared with the source, and (for administrators) a way to do it now. */
function DeletedAtSource({ source, isAdmin, onChanged }: { source: Source; isAdmin: boolean; onChanged: (patch: Partial<Source>) => void }) {
  const { t, locale } = useI18n();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ReconcileResult | null>(null);
  const [error, setError] = useState("");
  const [warning, setWarning] = useState(source.reconcileWarning || "");
  const [last, setLast] = useState<{ at: string | null; removed: number | null }>({
    at: source.lastReconcileAt ?? null, removed: source.lastReconcileDeleted ?? null,
  });

  const check = async (force: boolean) => {
    setBusy(true);
    setError("");
    try {
      const r = await reconcileSource(source.id, force);
      setResult(r);
      if (r.status === "done") {
        const at = new Date().toISOString();
        setLast({ at, removed: r.deletedDocuments });
        setWarning("");
        onChanged({ lastReconcileAt: at, lastReconcileDeleted: r.deletedDocuments, reconcileWarning: null });
      } else if (r.status === "aborted") {
        setWarning(r.reason);
        onChanged({ reconcileWarning: r.reason });
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="mt-5 border-t border-border pt-4" aria-labelledby="gov-deleted">
      <h3 id="gov-deleted" className="text-2sm font-medium text-card-foreground">{t("gov.deleted.title")}</h3>
      <p className="mt-1 text-2xs text-muted-foreground">{t("gov.deleted.help")}</p>
      <p className="mt-2 text-2sm text-foreground">
        {last.at
          ? t("gov.deleted.last", { when: new Date(last.at).toLocaleString(locale), count: last.removed ?? 0 })
          : t("gov.deleted.never")}
      </p>
      {warning && <p role="status" className="mt-2 rounded-lg border border-warning/50 bg-warning/10 px-3 py-2 text-2sm text-warning">{warning}</p>}
      {result?.status === "unsupported" && <p role="status" className="mt-2 text-2sm text-muted-foreground">{result.reason}</p>}
      {result?.status === "done" && <p role="status" className="mt-2 text-2sm text-success">{t("gov.deleted.done", { count: result.deletedDocuments })}</p>}
      {error && <p role="alert" className="mt-2 text-2sm text-destructive">{error}</p>}
      {isAdmin && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button onClick={() => check(false)} disabled={busy} className="rounded-lg border border-border px-3 py-1.5 text-2sm font-medium text-foreground hover:bg-secondary disabled:opacity-60">
            {busy ? t("gov.deleted.checking") : t("gov.deleted.check")}
          </button>
          {result?.status === "aborted" && result.canForce && (
            <button onClick={() => check(true)} disabled={busy} className="rounded-lg border border-destructive/40 px-3 py-1.5 text-2sm font-medium text-destructive hover:bg-destructive/10 disabled:opacity-60">
              {t("gov.deleted.force")}
            </button>
          )}
        </div>
      )}
    </section>
  );
}

/** Edit who answers for a source and how sensitive it is; administrators approve here. */
export default function SourceGovernanceDialog({
  source, isAdmin, onClose, onSaved, onReconciled,
}: {
  source: Source;
  isAdmin: boolean;
  onClose: () => void;
  onSaved: (updated: Source) => void;
  /** The deletion check ran: fields to merge into the listed source. */
  onReconciled?: (patch: Partial<Source>) => void;
}) {
  const { t } = useI18n();
  const [form, setForm] = useState({
    classification: source.classification || "internal",
    steward: source.stewardEmail || "",
    purpose: source.purpose || "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async (approve: boolean) => {
    setBusy(true);
    setError("");
    try {
      let updated = await updateSource(source.id, {
        classification: form.classification, steward_email: form.steward, purpose: form.purpose,
      });
      if (approve) updated = await approveSource(source.id);
      updated.projectIds = source.projectIds;
      onSaved(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-labelledby="gov-title">
      <div className="w-full max-w-lg rounded-xl border border-border bg-card p-6 shadow-xl">
        <h2 id="gov-title" className="text-base font-semibold text-card-foreground">{t("gov.title", { name: source.name })}</h2>
        <p className="mt-1 text-2sm text-muted-foreground">{t("gov.subtitle")}</p>
        {source.awaitingApproval && (
          <p className="mt-3 rounded-lg border border-warning/50 bg-warning/10 px-3 py-2 text-2sm text-warning">{t("gov.awaitingNote")}</p>
        )}
        <div className="mt-4"><GovernanceFields value={form} onChange={setForm} /></div>
        <DeletedAtSource source={source} isAdmin={isAdmin} onChanged={onReconciled ?? (() => {})} />
        {error && <p role="alert" className="mt-3 text-2sm text-destructive">{error}</p>}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <button onClick={onClose} disabled={busy} className="rounded-lg border border-border px-3 py-1.5 text-2sm text-foreground hover:bg-secondary">{t("common.cancel")}</button>
          <button onClick={() => run(false)} disabled={busy} className="rounded-lg border border-border px-3 py-1.5 text-2sm font-medium text-foreground hover:bg-secondary disabled:opacity-60">{t("common.save")}</button>
          {isAdmin && source.awaitingApproval && (
            <button onClick={() => run(true)} disabled={busy} className="rounded-lg bg-primary px-3 py-1.5 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-60">{t("gov.saveApprove")}</button>
          )}
        </div>
      </div>
    </div>
  );
}
