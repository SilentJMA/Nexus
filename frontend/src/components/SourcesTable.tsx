"use client";

import type { Source } from "@/lib/api";

interface SourcesTableProps {
  sources: Source[];
  onEdit?: (source: Source) => void;
  onDelete?: (source: Source) => void;
  onSync?: (source: Source) => void;
}

const TYPE_LABELS: Record<Source["type"], { label: string; color: string }> = {
  slack: { label: "Slack", color: "bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400" },
  code: { label: "Code", color: "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-400" },
  wiki: { label: "Wiki", color: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400" },
  custom: { label: "Custom", color: "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400" },
};

const STATUS_CONFIG: Record<Source["status"], { label: string; dotColor: string }> = {
  healthy: { label: "Healthy", dotColor: "bg-emerald-500" },
  warning: { label: "Warning", dotColor: "bg-amber-500" },
  error: { label: "Error", dotColor: "bg-red-500" },
};

export default function SourcesTable({ sources, onEdit, onDelete, onSync }: SourcesTableProps) {
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table className="w-full text-start">
        <thead>
          <tr className="border-b border-border">
            <th className="px-5 py-3.5 text-start text-2sm font-semibold text-muted-foreground">Name</th>
            <th className="px-5 py-3.5 text-start text-2sm font-semibold text-muted-foreground">Type</th>
            <th className="px-5 py-3.5 text-start text-2sm font-semibold text-muted-foreground">Status</th>
            <th className="px-5 py-3.5 text-start text-2sm font-semibold text-muted-foreground">Documents</th>
            <th className="px-5 py-3.5 text-start text-2sm font-semibold text-muted-foreground">Last Sync</th>
            <th className="px-5 py-3.5 text-start text-2sm font-semibold text-muted-foreground">Schedule</th>
            {(onEdit || onDelete || onSync) && (
              <th className="px-5 py-3.5 text-end text-2sm font-semibold text-muted-foreground">Actions</th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {sources.map((source) => {
            const typeInfo = TYPE_LABELS[source.type];
            const statusInfo = STATUS_CONFIG[source.status];

            return (
              <tr key={source.id} className="transition-colors hover:bg-muted/50">
                <td className="px-5 py-3.5">
                  <span className="text-sm font-medium text-card-foreground">{source.name}</span>
                </td>
                <td className="px-5 py-3.5">
                  <span className={`inline-flex items-center rounded-md px-2 py-1 text-2xs font-medium ${typeInfo.color}`}>
                    {typeInfo.label}
                  </span>
                </td>
                <td className="px-5 py-3.5">
                  <div className="flex items-center gap-2">
                    <span className={`inline-block h-2 w-2 rounded-full ${statusInfo.dotColor}`} />
                    <span className="text-2sm text-card-foreground">{statusInfo.label}</span>
                  </div>
                </td>
                <td className="px-5 py-3.5">
                  <span className="text-2sm text-muted-foreground">{source.documentCount.toLocaleString()}</span>
                </td>
                <td className="px-5 py-3.5">
                  <span className="text-2sm text-muted-foreground">{source.lastSync}</span>
                </td>
                <td className="px-5 py-3.5">
                  <span className="text-2sm text-muted-foreground">{source.schedule}</span>
                </td>
                {(onEdit || onDelete || onSync) && (
                  <td className="px-5 py-3.5 text-end">
                    <div className="flex items-center justify-end gap-3">
                      {onSync && (
                        <button
                          onClick={() => onSync(source)}
                          className="text-2sm font-medium text-muted-foreground hover:text-foreground hover:underline"
                        >
                          Sync
                        </button>
                      )}
                      {onEdit && (
                        <button
                          onClick={() => onEdit(source)}
                          className="text-2sm font-medium text-primary hover:underline"
                        >
                          Edit
                        </button>
                      )}
                      {onDelete && (
                        <button
                          onClick={() => onDelete(source)}
                          className="text-2sm font-medium text-destructive hover:underline"
                        >
                          Delete
                        </button>
                      )}
                    </div>
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
