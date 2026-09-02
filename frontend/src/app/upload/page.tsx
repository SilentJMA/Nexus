"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { fetchUploads, uploadFile, deleteUpload, type UploadedFile } from "@/lib/api";

const ALLOWED_EXTENSIONS = [".md", ".txt", ".pdf", ".csv", ".json", ".html", ".rst"];

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

const EXT_COLORS: Record<string, string> = {
  ".pdf": "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400",
  ".md": "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400",
  ".txt": "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-400",
  ".csv": "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400",
  ".json": "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400",
  ".html": "bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400",
  ".rst": "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-400",
};

export default function UploadPage() {
  const [uploads, setUploads] = useState<UploadedFile[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tags, setTags] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadUploads = useCallback(async () => {
    const data = await fetchUploads();
    setUploads(data);
    setLoading(false);
  }, []);

  useEffect(() => {
    loadUploads();
  }, [loadUploads]);

  const handleFiles = async (files: FileList | File[]) => {
    setError(null);
    setUploading(true);

    const tagList = tags
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);

    for (const file of Array.from(files)) {
      const ext = "." + file.name.split(".").pop()?.toLowerCase();
      if (!ALLOWED_EXTENSIONS.includes(ext)) {
        setError(`Unsupported file type: ${ext}`);
        continue;
      }
      try {
        await uploadFile(file, tagList);
      } catch (err) {
        setError((err as Error).message);
      }
    }

    setUploading(false);
    await loadUploads();
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (e.dataTransfer.files.length > 0) {
      handleFiles(e.dataTransfer.files);
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteUpload(id);
      setUploads((prev) => prev.filter((u) => u.id !== id));
      setDeleteConfirm(null);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-foreground">Upload Documents</h1>
        <p className="mt-1 text-2sm text-muted-foreground">
          Upload files to add them to your knowledge base. Supported formats: MD, TXT, PDF, CSV, JSON, HTML, RST.
        </p>
      </div>

      {/* Dropzone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
        onClick={() => fileInputRef.current?.click()}
        className={`cursor-pointer rounded-xl border-2 border-dashed p-12 text-center transition-colors ${
          dragOver
            ? "border-primary bg-primary/5"
            : "border-border hover:border-primary/50 hover:bg-secondary/50"
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept={ALLOWED_EXTENSIONS.join(",")}
          className="hidden"
          onChange={(e) => {
            if (e.target.files?.length) handleFiles(e.target.files);
            e.target.value = "";
          }}
        />
        <svg className="mx-auto h-12 w-12 text-muted-foreground" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5m-13.5-9L12 3m0 0 4.5 4.5M12 3v13.5" />
        </svg>
        <p className="mt-4 text-2sm font-medium text-card-foreground">
          {uploading ? "Uploading..." : "Drop files here or click to browse"}
        </p>
        <p className="mt-1 text-2xs text-muted-foreground">
          MD, TXT, PDF, CSV, JSON, HTML, RST — max 50 MB per file
        </p>
      </div>

      {/* Tags input */}
      <div className="rounded-xl border border-border bg-card px-6 py-4">
        <label className="mb-1.5 block text-2sm font-medium text-card-foreground">Tags (optional)</label>
        <input
          type="text"
          value={tags}
          onChange={(e) => setTags(e.target.value)}
          placeholder="e.g. engineering, onboarding, api-docs"
          className="form-input"
        />
        <p className="mt-1 text-2xs text-muted-foreground">Comma-separated tags applied to newly uploaded files</p>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-2sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-400">
          {error}
          <button onClick={() => setError(null)} className="ml-2 font-medium underline">
            Dismiss
          </button>
        </div>
      )}

      {/* Files table */}
      <div className="rounded-xl border border-border bg-card">
        <div className="border-b border-border px-6 py-4">
          <h2 className="text-sm font-semibold text-card-foreground">Uploaded Files</h2>
          <p className="mt-0.5 text-2xs text-muted-foreground">
            {uploads.length} file{uploads.length !== 1 ? "s" : ""} uploaded
          </p>
        </div>

        {loading ? (
          <div className="px-6 py-8 text-center text-2sm text-muted-foreground">Loading...</div>
        ) : uploads.length === 0 ? (
          <div className="px-6 py-12 text-center">
            <svg className="mx-auto h-10 w-10 text-muted-foreground/50" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m6.75 12H9.75m0 0-2.625 2.625M9.75 15l-2.625-2.625M13.5 2.25H6.75a2.25 2.25 0 0 0-2.25 2.25v15a2.25 2.25 0 0 0 2.25 2.25h10.5a2.25 2.25 0 0 0 2.25-2.25V7.5L13.5 2.25Z" />
            </svg>
            <p className="mt-3 text-2sm text-muted-foreground">No files uploaded yet</p>
            <p className="mt-1 text-2xs text-muted-foreground">Drop files above to get started</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-border text-left text-2xs font-medium uppercase tracking-wider text-muted-foreground">
                  <th className="px-6 py-3">File</th>
                  <th className="px-6 py-3">Type</th>
                  <th className="px-6 py-3">Size</th>
                  <th className="px-6 py-3">Chunks</th>
                  <th className="px-6 py-3">Tags</th>
                  <th className="px-6 py-3">Uploaded</th>
                  <th className="px-6 py-3"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {uploads.map((file) => (
                  <tr key={file.id} className="hover:bg-secondary/50">
                    <td className="whitespace-nowrap px-6 py-3.5 text-2sm font-medium text-card-foreground">
                      {file.name}
                    </td>
                    <td className="whitespace-nowrap px-6 py-3.5">
                      <span className={`inline-block rounded px-2 py-0.5 text-2xs font-medium ${EXT_COLORS[file.extension] || EXT_COLORS[".txt"]}`}>
                        {file.extension.replace(".", "").toUpperCase()}
                      </span>
                    </td>
                    <td className="whitespace-nowrap px-6 py-3.5 text-2sm text-muted-foreground">
                      {formatSize(file.size)}
                    </td>
                    <td className="whitespace-nowrap px-6 py-3.5 text-2sm text-muted-foreground">
                      {file.document_count}
                    </td>
                    <td className="px-6 py-3.5">
                      {file.tags.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {file.tags.map((tag) => (
                            <span key={tag} className="rounded-full bg-secondary px-2 py-0.5 text-2xs text-muted-foreground">
                              {tag}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <span className="text-2xs text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-6 py-3.5 text-2xs text-muted-foreground">
                      {formatDate(file.uploaded_at)}
                    </td>
                    <td className="whitespace-nowrap px-6 py-3.5 text-right">
                      {deleteConfirm === file.id ? (
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => handleDelete(file.id)}
                            className="rounded px-2 py-1 text-2xs font-medium text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20"
                          >
                            Confirm
                          </button>
                          <button
                            onClick={() => setDeleteConfirm(null)}
                            className="rounded px-2 py-1 text-2xs text-muted-foreground hover:bg-secondary"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          onClick={() => setDeleteConfirm(file.id)}
                          className="rounded p-1 text-muted-foreground hover:bg-secondary hover:text-red-600 dark:hover:text-red-400"
                        >
                          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                            <path strokeLinecap="round" strokeLinejoin="round" d="m14.74 9-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 0 1-2.244 2.077H8.084a2.25 2.25 0 0 1-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 0 0-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 0 1 3.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 0 0-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 0 0-7.5 0" />
                          </svg>
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
