"use client";

import { useState } from "react";
import SourcesTable from "@/components/SourcesTable";
import { MOCK_SOURCES } from "@/lib/api";

export default function SourcesPage() {
  const [showAddModal, setShowAddModal] = useState(false);

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">Data Sources</h1>
          <p className="mt-1 text-2sm text-muted-foreground">Manage connectors and sync schedules</p>
        </div>
        <button
          onClick={() => setShowAddModal(true)}
          className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-2sm font-medium text-primary-foreground hover:opacity-90"
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
          </svg>
          Add Source
        </button>
      </div>

      <SourcesTable sources={MOCK_SOURCES} />
    </div>
  );
}
