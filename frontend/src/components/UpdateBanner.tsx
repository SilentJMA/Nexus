"use client";

import { useState, useEffect } from "react";
import { checkVersion, type VersionInfo } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function UpdateBanner() {
  const { t } = useI18n();
  const [info, setInfo] = useState<VersionInfo | null>(null);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    const dismissedVersion = localStorage.getItem("nexus-update-dismissed");

    checkVersion().then((data) => {
      if (!data?.update_available) return;
      if (dismissedVersion === data.latest_version) return;
      setInfo(data);
    });
  }, []);

  if (!info || dismissed) return null;

  const handleDismiss = () => {
    setDismissed(true);
    if (info.latest_version) {
      localStorage.setItem("nexus-update-dismissed", info.latest_version);
    }
  };

  return (
    <div className="mx-4 mt-2 flex items-center justify-between gap-3 rounded-lg border border-primary/30 bg-primary/5 px-4 py-2.5 lg:mx-6">
      <div className="flex items-center gap-3 min-w-0">
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10">
          <svg className="h-4 w-4 text-primary" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
          </svg>
        </div>
        <div className="min-w-0">
          <p className="text-2sm font-medium text-foreground">
            {t("upd.available", { version: info.latest_version || "" })}
          </p>
          {info.release_name && (
            <p className="truncate text-2xs text-muted-foreground">{info.release_name}</p>
          )}
          <p className="text-2xs text-muted-foreground">
            {(info.commits_behind ?? 0) > 0 ? `${t("upd.behind", { n: info.commits_behind ?? 0 })} ` : ""}
            {t("upd.howTo")}{" "}
            <code className="rounded bg-secondary px-1 py-0.5 font-mono text-foreground">{info.update_command ?? "./setup.sh update"}</code>
            {" "}— {t("upd.safe")}
          </p>
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        {info.release_url && (
          <a
            href={info.release_url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-2xs font-medium text-primary-foreground hover:bg-primary/90"
          >
            {t("upd.viewRelease")}
            <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M13.5 6H5.25A2.25 2.25 0 003 8.25v10.5A2.25 2.25 0 005.25 21h10.5A2.25 2.25 0 0018 18.75V10.5m-10.5 6L21 3m0 0h-5.25M21 3v5.25" />
            </svg>
          </a>
        )}
        <button
          onClick={handleDismiss}
          className="rounded-md p-1 text-muted-foreground hover:bg-secondary hover:text-foreground"
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>
      </div>
    </div>
  );
}
