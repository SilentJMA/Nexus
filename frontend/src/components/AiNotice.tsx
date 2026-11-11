"use client";

import { useEffect, useState } from "react";
import { fetchPolicy, type PolicyInfo } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * The line that tells people they are talking to an AI system. Shown under
 * the question box and at the top of the acceptance dialog, from one source:
 * the configured text, or the translated default when none is configured.
 */
export function useAiNotice(): { text: string; privacyUrl: string; policy: PolicyInfo | null } {
  const { t } = useI18n();
  const [policy, setPolicy] = useState<PolicyInfo | null>(null);
  useEffect(() => {
    let live = true;
    fetchPolicy().then((p) => { if (live) setPolicy(p); });
    return () => { live = false; };
  }, []);
  return {
    text: policy?.ai_notice || t("policy.aiNotice"),
    privacyUrl: policy?.privacy_notice_url ?? "",
    policy,
  };
}

export default function AiNotice({ className = "" }: { className?: string }) {
  const { t } = useI18n();
  const { text, privacyUrl } = useAiNotice();
  return (
    <p className={`text-2xs text-muted-foreground ${className}`} data-testid="ai-notice">
      {text}
      {privacyUrl && (
        <>
          {" "}
          <a href={privacyUrl} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2 hover:text-foreground">
            {t("policy.privacyLink")}
          </a>
        </>
      )}
    </p>
  );
}
