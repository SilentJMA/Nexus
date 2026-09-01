"use client";

import { useState, useEffect, useCallback } from "react";
import SourcesTable from "@/components/SourcesTable";
import { fetchSources, createSource, updateSource, deleteSource, type Source } from "@/lib/api";

export default function SourcesPage() {
  const [sources, setSources] = useState<Source[]>([]);
  const [loading, setLoading] = useState(true);
  const [showAddModal, setShowAddModal] = useState(false);
  const [editTarget, setEditTarget] = useState<Source | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Source | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const loadSources = useCallback(async () => {
    setLoading(true);
    const data = await fetchSources();
    setSources(data);
    setLoading(false);
  }, []);

  useEffect(() => { loadSources(); }, [loadSources]);

  const handleCreate = async (name: string, type: string, schedule: string) => {
    setError(null);
    try {
      const newSource = await createSource({ name, type, sync_schedule: schedule || undefined });
      setSources((prev) => [...prev, newSource]);
      setShowAddModal(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create source");
    }
  };

  const handleEdit = async (name: string, schedule: string) => {
    if (!editTarget) return;
    setError(null);
    try {
      const updated = await updateSource(editTarget.id, { name, sync_schedule: schedule });
      setSources((prev) => prev.map((s) => (s.id === editTarget.id ? updated : s)));
      setEditTarget(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update source");
    }
  };

  const handleSync = (source: Source) => {
    setToast(`Syncing ${source.name}...`);
    setTimeout(() => setToast(null), 3000);
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setError(null);
    try {
      await deleteSource(deleteTarget.id);
      setSources((prev) => prev.filter((s) => s.id !== deleteTarget.id));
      setDeleteTarget(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete source");
    }
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">Data Sources</h1>
          <p className="mt-1 text-2sm text-muted-foreground">
            Manage connectors and sync schedules{" "}
            <span className="text-muted-foreground/60">({sources.length} total)</span>
          </p>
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

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-2sm text-destructive">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-border bg-card px-5 py-12 text-center text-2sm text-muted-foreground">
          Loading sources...
        </div>
      ) : sources.length === 0 ? (
        <div className="rounded-xl border border-border bg-card px-5 py-12 text-center">
          <p className="text-sm text-muted-foreground">No data sources configured yet.</p>
          <button
            onClick={() => setShowAddModal(true)}
            className="mt-3 text-2sm font-medium text-primary hover:underline"
          >
            Add your first source
          </button>
        </div>
      ) : (
        <SourcesTable sources={sources} onEdit={(source) => setEditTarget(source)} onDelete={(source) => setDeleteTarget(source)} onSync={handleSync} />
      )}

      {/* Add Source Modal */}
      {showAddModal && (
        <AddSourceModal
          onClose={() => { setShowAddModal(false); setError(null); }}
          onCreate={handleCreate}
        />
      )}

      {/* Edit Source Modal */}
      {editTarget && (
        <EditSourceModal
          source={editTarget}
          onClose={() => { setEditTarget(null); setError(null); }}
          onSave={handleEdit}
        />
      )}

      {/* Sync toast */}
      {toast && (
        <div className="fixed bottom-6 end-6 z-50 flex items-center gap-3 rounded-lg border border-border bg-card px-4 py-3 shadow-lg">
          <svg className="h-5 w-5 animate-spin text-primary" fill="none" viewBox="0 0 24 24">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
          </svg>
          <span className="text-2sm text-card-foreground">{toast}</span>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="mx-4 w-full max-w-md rounded-xl border border-border bg-card p-6 shadow-xl">
            <h2 className="text-lg font-semibold text-card-foreground">Delete Source</h2>
            <p className="mt-2 text-2sm text-muted-foreground">
              Are you sure you want to delete <strong>{deleteTarget.name}</strong>? This will remove all associated data and cannot be undone.
            </p>
            <div className="mt-6 flex justify-end gap-3">
              <button
                onClick={() => setDeleteTarget(null)}
                className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
              >
                Cancel
              </button>
              <button
                onClick={handleDelete}
                className="rounded-lg bg-destructive px-4 py-2 text-2sm font-medium text-destructive-foreground hover:opacity-90"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function AddSourceModal({ onClose, onCreate }: { onClose: () => void; onCreate: (name: string, type: string, schedule: string) => void }) {
  const [name, setName] = useState("");
  const [type, setType] = useState("slack");
  const [schedule, setSchedule] = useState("Every 15 min");

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="mx-4 w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
        <div className="border-b border-border px-6 py-4">
          <h2 className="text-lg font-semibold text-card-foreground">Add Data Source</h2>
          <p className="mt-0.5 text-2xs text-muted-foreground">Connect a new data source to your knowledge base</p>
        </div>
        <div className="space-y-4 px-6 py-5">
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Name</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., engineering-slack"
              className="form-input"
              autoFocus
            />
          </div>
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Type</label>
            <select value={type} onChange={(e) => setType(e.target.value)} className="form-input">
              <option value="slack">Slack</option>
              <option value="code">Code Repository</option>
              <option value="wiki">Wiki / Confluence</option>
              <option value="custom">Custom</option>
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Sync Schedule</label>
            <select value={schedule} onChange={(e) => setSchedule(e.target.value)} className="form-input">
              <option value="Every 15 min">Every 15 minutes</option>
              <option value="Every 30 min">Every 30 minutes</option>
              <option value="Every 1 hour">Every hour</option>
              <option value="Every 6 hours">Every 6 hours</option>
              <option value="Every 24 hours">Daily</option>
            </select>
          </div>
        </div>
        <div className="flex justify-end gap-3 border-t border-border px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
          >
            Cancel
          </button>
          <button
            onClick={() => name.trim() && onCreate(name.trim(), type, schedule)}
            disabled={!name.trim()}
            className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            Add Source
          </button>
        </div>
      </div>
    </div>
  );
}

function EditSourceModal({ source, onClose, onSave }: { source: Source; onClose: () => void; onSave: (name: string, schedule: string) => void }) {
  const [name, setName] = useState(source.name);
  const [schedule, setSchedule] = useState(source.schedule);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="mx-4 w-full max-w-lg rounded-xl border border-border bg-card shadow-xl">
        <div className="border-b border-border px-6 py-4">
          <h2 className="text-lg font-semibold text-card-foreground">Edit Source</h2>
          <p className="mt-0.5 text-2xs text-muted-foreground">Update source name or sync schedule</p>
        </div>
        <div className="space-y-4 px-6 py-5">
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Name</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="form-input"
              autoFocus
            />
          </div>
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Type</label>
            <input type="text" value={source.type} disabled className="form-input opacity-60" />
          </div>
          <div>
            <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Sync Schedule</label>
            <select value={schedule} onChange={(e) => setSchedule(e.target.value)} className="form-input">
              <option value="Every 15 min">Every 15 minutes</option>
              <option value="Every 30 min">Every 30 minutes</option>
              <option value="Every 1 hour">Every hour</option>
              <option value="Every 6 hours">Every 6 hours</option>
              <option value="Every 24 hours">Daily</option>
              <option value="Manual">Manual</option>
            </select>
          </div>
        </div>
        <div className="flex justify-end gap-3 border-t border-border px-6 py-4">
          <button
            onClick={onClose}
            className="rounded-lg border border-border px-4 py-2 text-2sm font-medium text-foreground hover:bg-secondary"
          >
            Cancel
          </button>
          <button
            onClick={() => name.trim() && onSave(name.trim(), schedule)}
            disabled={!name.trim()}
            className="rounded-lg bg-primary px-4 py-2 text-2sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
          >
            Save Changes
          </button>
        </div>
      </div>
    </div>
  );
}
