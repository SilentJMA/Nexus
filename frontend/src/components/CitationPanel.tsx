"use client";

import type { Citation } from "@/lib/api";

interface CitationPanelProps {
  citations: Citation[];
}

const SOURCE_ICONS: Record<string, string> = {
  slack: "#",
  code: "</>",
  wiki: "W",
  document: "D",
  other: "?",
};

export default function CitationPanel({ citations }: CitationPanelProps) {
  if (citations.length === 0) {
    return null;
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800">
      <div className="border-b border-gray-200 px-4 py-3 dark:border-gray-700">
        <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">
          Sources ({citations.length})
        </h3>
      </div>
      <ul className="divide-y divide-gray-100 dark:divide-gray-700">
        {citations.map((citation) => (
          <li key={citation.id} className="px-4 py-3">
            <a
              href={citation.url}
              target="_blank"
              rel="noopener noreferrer"
              className="group block"
            >
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded bg-gray-100 text-xs font-mono font-medium text-gray-600 dark:bg-gray-700 dark:text-gray-400">
                  {SOURCE_ICONS[citation.source_type] || SOURCE_ICONS.other}
                </span>
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-blue-600 group-hover:underline dark:text-blue-400">
                    {citation.source_name}
                  </p>
                  <p className="mt-0.5 line-clamp-2 text-xs text-gray-500 dark:text-gray-400">
                    {citation.snippet}
                  </p>
                </div>
              </div>
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}
