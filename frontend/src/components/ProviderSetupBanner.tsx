"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { fetchProviderStatus, type ProviderStatus } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * Warns that syncs and questions will fail until every LLM capability is
 * configured. Not dismissible: it disappears once the providers are set up.
 * Re-checked on navigation so it clears right after saving Settings.
 */
export default function ProviderSetupBanner() {
  const { t } = useI18n();
  const pathname = usePathname();
  const [status, setStatus] = useState<ProviderStatus | null>(null);

  useEffect(() => {
    fetchProviderStatus().then(setStatus);
  }, [pathname]);

  if (!status || status.ready) return null;

  const missing = Object.keys(status.problems).join(", ");

  return (
    <div className="mx-4 mt-2 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/40 bg-warning/10 px-4 py-2.5 lg:mx-6">
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-warning/20">
          <svg className="h-4 w-4 text-warning" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-9 3.75h.008v.008H12v-.008Z" />
          </svg>
        </div>
        <div className="min-w-0">
          <p className="text-2sm font-medium text-foreground">{t("prov.bannerTitle")}</p>
          <p className="text-2xs text-muted-foreground">{t("prov.bannerBody", { missing })}</p>
        </div>
      </div>
      {pathname !== "/settings" && (
        <Link
          href="/settings?tab=providers"
          className="shrink-0 rounded-lg bg-primary px-3 py-1.5 text-2xs font-medium text-primary-foreground hover:bg-primary/90"
        >
          {t("prov.configure")}
        </Link>
      )}
    </div>
  );
}
