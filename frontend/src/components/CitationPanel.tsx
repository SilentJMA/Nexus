"use client";

import { useState } from "react";
import type { Citation } from "@/lib/api";

interface CitationPanelProps {
  citations: Citation[];
  collapsible?: boolean;
}

const SOURCE_ICONS: Record<string, { icon: string; color: string }> = {
  slack: {
    icon: "#",
    color: "bg-purple-100 text-purple-600 dark:bg-purple-900/30 dark:text-purple-400",
  },
  code: {
    icon: "</>",
    color: "bg-blue-100 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400",
  },
  wiki: {
    icon: "W",
    color: "bg-emerald-100 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400",
  },
  document: {
    icon: "D",
    color: "bg-amber-100 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400",
  },
  other: {
    icon: "?",
    color: "bg-secondary text-muted-foreground",
  },
};

export default function CitationPanel({
  citations,
  collapsible = false,
}: CitationPanelProps) {
  const [collapsed, setCollapsed] = useState(false);

  if (citations.length === 0) {
    return null;
  }

  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <h3 className="text-sm font-semibold text-card-foreground">
          Sources ({citations.length})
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
            const sourceInfo =
              SOURCE_ICONS[citation.source_type] || SOURCE_ICONS.other;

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
                      className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-xs font-mono font-semibold ${sourceInfo.color}`}
                    >
                      {sourceInfo.icon}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-primary group-hover:underline">
                        {citation.source_name}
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
