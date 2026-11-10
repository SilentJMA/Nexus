import type { ReactNode } from "react";

/**
 * Single source of truth for how a data-source TYPE is presented across the app
 * (Sources table, Dashboard, Analytics, Citation panel): its label, its
 * borderless color-500/10 tint, and its icon. Keep every source-type badge
 * wired through here so they stay visually consistent.
 */

export type SourceTypeKey = "code" | "slack" | "wiki" | "custom" | "other";

// Normalize the various strings the backend/frontend use into a canonical key.
// The query pipeline maps "custom" -> "document" for citations, so accept both.
function normalize(type: string | null | undefined): SourceTypeKey {
  switch ((type || "").toLowerCase()) {
    case "code":
    case "github":
      return "code";
    case "slack":
      return "slack";
    case "wiki":
      return "wiki";
    case "custom":
    case "document":
    case "documents":
      return "custom";
    default:
      return "other";
  }
}

interface TypeMeta {
  label: string;
  /** Badge tint: background + text, works in light and dark. */
  tint: string;
  /** Renders the icon at the given tailwind size classes. */
  icon: (cls: string) => ReactNode;
}

const META: Record<SourceTypeKey, TypeMeta> = {
  code: {
    label: "GitHub",
    tint: "bg-indigo-500/10 text-indigo-600 dark:text-indigo-400",
    icon: (cls) => (
      <svg viewBox="0 0 24 24" fill="currentColor" className={cls}>
        <path fillRule="evenodd" clipRule="evenodd" d="M12 2C6.48 2 2 6.58 2 12.25c0 4.53 2.87 8.37 6.84 9.73.5.09.68-.22.68-.49 0-.24-.01-.87-.01-1.71-2.78.62-3.37-1.37-3.37-1.37-.45-1.18-1.11-1.5-1.11-1.5-.91-.64.07-.62.07-.62 1 .07 1.53 1.06 1.53 1.06.89 1.56 2.34 1.11 2.91.85.09-.66.35-1.11.63-1.36-2.22-.26-4.56-1.14-4.56-5.05 0-1.12.39-2.03 1.03-2.74-.1-.26-.45-1.3.1-2.71 0 0 .84-.28 2.75 1.05a9.36 9.36 0 0 1 5 0c1.91-1.33 2.75-1.05 2.75-1.05.55 1.41.2 2.45.1 2.71.64.71 1.03 1.62 1.03 2.74 0 3.92-2.34 4.78-4.57 5.04.36.32.68.94.68 1.9 0 1.37-.01 2.48-.01 2.82 0 .27.18.59.69.49A10.02 10.02 0 0 0 22 12.25C22 6.58 17.52 2 12 2Z" />
      </svg>
    ),
  },
  slack: {
    label: "Slack",
    tint: "bg-violet-500/10 text-violet-600 dark:text-violet-400",
    icon: (cls) => (
      <svg viewBox="0 0 24 24" fill="currentColor" className={cls}>
        <path d="M5.04 15.17a2.53 2.53 0 0 1-2.52 2.52A2.53 2.53 0 0 1 0 15.17a2.52 2.52 0 0 1 2.52-2.52h2.52v2.52Zm1.27 0a2.52 2.52 0 0 1 2.52-2.52 2.52 2.52 0 0 1 2.52 2.52v6.31A2.53 2.53 0 0 1 8.83 24a2.53 2.53 0 0 1-2.52-2.52v-6.31Z" />
        <path d="M8.83 5.04a2.53 2.53 0 0 1-2.52-2.52A2.53 2.53 0 0 1 8.83 0a2.53 2.53 0 0 1 2.52 2.52v2.52H8.83Zm0 1.27a2.52 2.52 0 0 1 2.52 2.52 2.52 2.52 0 0 1-2.52 2.52H2.52A2.53 2.53 0 0 1 0 8.83a2.53 2.53 0 0 1 2.52-2.52h6.31Z" />
        <path d="M18.96 8.83a2.53 2.53 0 0 1 2.52-2.52A2.53 2.53 0 0 1 24 8.83a2.52 2.52 0 0 1-2.52 2.52h-2.52V8.83Zm-1.27 0a2.52 2.52 0 0 1-2.52 2.52 2.52 2.52 0 0 1-2.52-2.52V2.52A2.53 2.53 0 0 1 15.17 0a2.53 2.53 0 0 1 2.52 2.52v6.31Z" />
        <path d="M15.17 18.96a2.53 2.53 0 0 1 2.52 2.52A2.53 2.53 0 0 1 15.17 24a2.53 2.53 0 0 1-2.52-2.52v-2.52h2.52Zm0-1.27a2.52 2.52 0 0 1-2.52-2.52 2.52 2.52 0 0 1 2.52-2.52h6.31A2.53 2.53 0 0 1 24 15.17a2.53 2.53 0 0 1-2.52 2.52h-6.31Z" />
      </svg>
    ),
  },
  wiki: {
    label: "Wiki",
    tint: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
    icon: (cls) => (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} className={cls}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M12 6.042A8.967 8.967 0 0 0 6 3.75c-1.052 0-2.062.18-3 .512v14.25A8.987 8.987 0 0 1 6 18c2.305 0 4.408.867 6 2.292m0-14.25a8.966 8.966 0 0 1 6-2.292c1.052 0 2.062.18 3 .512v14.25A8.987 8.987 0 0 0 18 18a8.967 8.967 0 0 0-6 2.292m0-14.25v14.25" />
      </svg>
    ),
  },
  custom: {
    label: "Custom",
    tint: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
    icon: (cls) => (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} className={cls}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m0 12.75h7.5m-7.5 3H12M10.5 2.25H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z" />
      </svg>
    ),
  },
  other: {
    label: "Other",
    tint: "bg-secondary text-muted-foreground",
    icon: (cls) => (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} className={cls}>
        <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m0 8.25h6m-6 3h6m3-9V21a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 21V4.5A1.5 1.5 0 0 1 6 3h6.75L18 8.25Z" />
      </svg>
    ),
  },
};

/** Resolve presentation metadata for any source-type string. */
export function sourceTypeMeta(type: string | null | undefined): TypeMeta {
  return META[normalize(type)];
}

/**
 * The name people know a source by. The storage type alone says "custom" for
 * Jira, Linear, Google Drive, uploaded documents and recordings alike, and
 * "wiki" for both Confluence and crawled pages — the config tells them apart.
 */
export function sourceKindLabel(type: string | null | undefined, config?: Record<string, unknown> | null): string {
  const cfg = config ?? {};
  if (type === "custom") {
    const provider = String(cfg.provider ?? "");
    if (provider === "jira") return "Jira";
    if (provider === "linear") return "Linear";
    if (provider === "google_drive") return "Google Drive";
    if (cfg.kind === "video") return "Video";
    if (cfg.kind === "audio") return "Audio";
    if (cfg.upload) return "Document";
    return "Web pages";
  }
  if (type === "wiki") {
    if (cfg.platform === "confluence") return "Confluence";
    if (cfg.platform === "notion") return "Notion";
    return "Web pages";
  }
  return sourceTypeMeta(type).label;
}
