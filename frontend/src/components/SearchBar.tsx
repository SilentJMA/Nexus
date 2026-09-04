"use client";

import { useState, useCallback } from "react";
import { useI18n } from "@/lib/i18n";

interface SearchBarProps {
  onSubmit: (query: string) => void;
  disabled?: boolean;
  placeholder?: string;
  variant?: "default" | "chat";
}

export default function SearchBar({
  onSubmit,
  disabled = false,
  placeholder,
  variant = "default",
}: SearchBarProps) {
  const { t } = useI18n();
  const ph = placeholder ?? t("searchBar.defaultPlaceholder");
  const [query, setQuery] = useState("");

  const handleSubmit = useCallback(() => {
    const trimmed = query.trim();
    if (trimmed && !disabled) {
      onSubmit(trimmed);
      if (variant === "chat") setQuery("");
    }
  }, [query, disabled, onSubmit, variant]);

  if (variant === "chat") {
    return (
      <div className="flex items-end gap-3 rounded-xl border border-border bg-card p-3 shadow-sm">
        <textarea
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleSubmit();
            }
          }}
          placeholder={ph}
          disabled={disabled}
          rows={1}
          className="max-h-32 min-h-[40px] flex-1 resize-none bg-transparent text-sm text-foreground placeholder-muted-foreground focus:outline-none disabled:opacity-50"
        />
        <button
          onClick={handleSubmit}
          disabled={disabled || !query.trim()}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-primary/50 disabled:opacity-40"
        >
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M6 12 3.269 3.125A59.769 59.769 0 0 1 21.485 12 59.768 59.768 0 0 1 3.27 20.875L5.999 12Zm0 0h7.5" />
          </svg>
        </button>
      </div>
    );
  }

  return (
    <div className="flex w-full max-w-2xl gap-2">
      <input
        type="text"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") handleSubmit();
        }}
        placeholder={ph}
        disabled={disabled}
        className="flex-1 rounded-lg border border-border bg-card px-4 py-3 text-sm text-foreground placeholder-muted-foreground focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50"
      />
      <button
        onClick={handleSubmit}
        disabled={disabled || !query.trim()}
        className="rounded-lg bg-primary px-5 py-3 text-sm font-medium text-primary-foreground hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-primary/50 disabled:opacity-40"
      >
        {t("searchBar.search")}
      </button>
    </div>
  );
}
