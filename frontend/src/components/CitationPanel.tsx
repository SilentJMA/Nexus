"use client";

import { useState } from "react";
import type { Citation } from "@/lib/api";
import { sourceTypeMeta } from "@/lib/sourceType";
import { useI18n, type TFunc } from "@/lib/i18n";

interface CitationPanelProps {
  citations: Citation[];
  collapsible?: boolean;
}

export default function CitationPanel({
  citations,
  collapsible = false,
}: CitationPanelProps) {
  const { t } = useI18n();
  const [collapsed, setCollapsed] = useState(false);

  if (citations.length === 0) {
    return null;
  }

  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <h3 className="text-sm font-semibold text-card-foreground">
          {t("cite.sources", { n: citations.length })}
        </h3>
        {collapsible && (
          <button
            onClick={() => setCollapsed(!collapsed)}
            className="text-muted-foreground hover:text-foreground"
          >
            <svg
              className={`h-4 w-4 transition-transform ${collapsed ? "rotate-180" : ""}`}
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={2}
            >
              <path strokeLinecap="round" strokeLinejoin="round" d="m19.5 8.25-7.5 7.5-7.5-7.5" />
            </svg>
          </button>
        )}
      </div>
      {!collapsed && (
        <ul className="divide-y divide-border">
          {citations.map((citation) => {
            const sourceInfo = sourceTypeMeta(citation.source_type);

            return (
              <li key={citation.id} className="px-4 py-3">
                <a
                  href={citation.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="group block"
                >
                  <div className="flex items-start gap-2.5">
                    <span
                      className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md ${sourceInfo.tint}`}
                    >
                      {sourceInfo.icon("h-4 w-4")}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-primary group-hover:underline">
                        {citation.source_name}
                        {locationLabel(citation, t) && (
                          <span className="ms-1.5 font-normal text-muted-foreground">· {locationLabel(citation, t)}</span>
                        )}
                      </p>
                      <p className="mt-0.5 line-clamp-2 text-2sm text-muted-foreground">
                        {citation.snippet}
                      </p>
                    </div>
                  </div>
                </a>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** "page 3", "pages 3–4", "slide 7", or "" when the source has no pages. */
function locationLabel(c: Citation, t: TFunc): string {
  if (c.page_start) {
    return c.page_end && c.page_end !== c.page_start
      ? t("cite.pages", { from: c.page_start, to: c.page_end })
      : t("cite.page", { n: c.page_start });
  }
  if (c.slide_start) {
    return c.slide_end && c.slide_end !== c.slide_start
      ? t("cite.slides", { from: c.slide_start, to: c.slide_end })
      : t("cite.slide", { n: c.slide_start });
  }
  return "";
}
