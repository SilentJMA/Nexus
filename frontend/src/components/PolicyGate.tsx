"use client";

import { useEffect, useState } from "react";
import { acceptPolicy, fetchPolicy, type PolicyInfo } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import MarkdownMessage from "@/components/MarkdownMessage";
import { useAiNotice } from "@/components/AiNotice";

/**
 * Blocks the app until the user has accepted the current acceptable-use
 * policy, when the installation requires it. Renders nothing otherwise.
 */
export default function PolicyGate() {
  const { t } = useI18n();
  const notice = useAiNotice();
  const [policy, setPolicy] = useState<PolicyInfo | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    let live = true;
    fetchPolicy().then((p) => { if (live) setPolicy(p); });
    return () => { live = false; };
  }, []);

  if (!policy || !policy.required || policy.accepted) return null;

  const accept = async () => {
    setSaving(true);
    setError(false);
    try {
      await acceptPolicy(policy.policy_version);
      setPolicy({ ...policy, accepted: true });
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="policy-gate-title"
    >
      <div className="flex max-h-[85vh] w-full max-w-xl flex-col rounded-xl border border-border bg-card shadow-xl">
        <div className="border-b border-border px-6 py-4">
          <h2 id="policy-gate-title" className="text-base font-semibold text-card-foreground">{t("policy.title")}</h2>
          <p className="mt-1 text-2sm text-muted-foreground">{t("policy.intro")}</p>
        </div>
        <div className="space-y-4 overflow-y-auto px-6 py-4">
          <p className="rounded-lg border border-border bg-muted/50 px-3 py-2 text-2sm text-foreground">{notice.text}</p>
          {policy.acceptable_use ? (
            <div className="text-2sm text-card-foreground"><MarkdownMessage content={policy.acceptable_use} /></div>
          ) : (
            <p className="text-2sm text-card-foreground">{t("policy.noText")}</p>
          )}
          {policy.privacy_notice_url && (
            <a href={policy.privacy_notice_url} target="_blank" rel="noopener noreferrer" className="inline-block text-2sm font-medium text-primary underline underline-offset-2">
              {t("policy.privacyLink")}
            </a>
          )}
        </div>
        <div className="flex items-center justify-end gap-3 border-t border-border px-6 py-4">
          {error && <p role="alert" className="me-auto text-2sm text-destructive">{t("policy.error")}</p>}
          <button
            onClick={accept}
            disabled={saving}
            autoFocus
            className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-60"
          >
            {saving ? t("policy.accepting") : t("policy.accept")}
          </button>
        </div>
      </div>
    </div>
  );
}
